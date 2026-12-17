"""Draft editable English listing fields from the manuscript without a remote model."""
from collections import Counter
import re

# Search terms describe the subject. They are hints, never KDP category IDs.
TOPICS = [
    ("Computers & Technology / Networking", "tcp udp ipv4 router ethernet subnetting packets protocols ipv6 bandwidth", "packet switching|data communication|network security|transport layer|routing protocols|IP addressing|wireless communication"),
    ("Law / Legal Education", "statute plaintiff litigation arbitration jurisdiction court legislation judicial constitution lawyer", "case law|legal principles|court decisions|dispute resolution|legal practice"),
    ("Business & Economics", "business marketing strategy founder startup customer revenue sales entrepreneurship funding", "business strategy|customer experience|market research|venture capital"),
    ("Computers & Technology / Programming", "python algorithm programming javascript compiler debugging software function database", "data structures|software development|coding exercises|programming languages"),
    ("Health & Wellness", "nutrition fitness wellness mindfulness anxiety meditation exercise stress diet", "mental health|healthy habits|stress management|physical activity"),
    ("Cooking / Recipes", "recipe ingredients tablespoons flour bake oven simmer teaspoon butter", "home cooking|meal preparation|baking recipes"),
    ("Science / Biology", "organism biology cells dna ecosystem species photosynthesis plants", "cell biology|natural science|plant life"),
    ("History", "century empire dynasty historical historians medieval revolution colonial", "world history|historical events|social history"),
    ("Fiction / Fantasy", "magic dragon wizard enchanted spell fairy magical kingdom witch", "magical adventure|fantasy world|fairy tale"),
    ("Fiction / Mystery", "detective clue suspect investigation crime mystery murder evidence", "crime investigation|murder mystery|detective story"),
    ("Poetry", "poem poems poetry stanza sonnet verse", "poetry collection|lyric verse"),
    ("Fiction / Books & Reading", "library shelves bookshelves bookmarks librarian dictionaries bookstore bookshop manuscripts reading readers", "reading adventures|library stories|book clubs|rare books|children's literature"),
]
STOP = set("""the and for with this that there their they these those were when what why where who which how you your are have has had from into but not can could only one two three each was all some then also very more its our her his she him them their out about before after until past between across would should will first last just chapter chapters part page pages unit notes figure table contents book books section introduction using used such through use end may any new other like than pdf under over often both while found being does most been here many some same example heard himself herself itself said told went looked made took began came introduced returning practise headings sem mca diagrams previous papers read already still during myself yourself among around almost soon another where within every without then only""".split())
WORDS = re.compile(r"[A-Za-z][A-Za-z0-9'-]{1,30}")

def listing(title, raw):
    text = re.sub(r"\[\[Figure \d+\]\]", "", raw[:100000])
    lines = [re.sub(r"\s+", " ", x).strip() for x in text.splitlines() if x.strip()]
    tokens = Counter(w.lower() for w in WORDS.findall(text + " " + title))
    if len(WORDS.findall(text)) < 5:
        return dict(description="", keywords=[], categories=[], sparse=True)
    matches = []
    for category, clues, hints in TOPICS:
        score = sum(word in tokens for word in clues.split())
        if score >= 3:
            matches.append((score, category, hints))
    matches.sort(reverse=True)
    categories = [m[1] for m in matches[:3] if m[0] >= matches[0][0]*.65]
    children = bool(re.search(r"\b(children.s|kids?|young readers?)\b", title, re.I))
    narrative = children or (tokens["said"] >= 3 and tokens["she"] + tokens["he"] > 5)
    if narrative:
        categories = [c for c in categories if c.startswith("Fiction")]
        if children:
            categories = ["Children’s Books / Literature & Fiction"]
        elif not categories:
            categories = ["Literature & Fiction"]
    exclude = set(title.lower().split()) | STOP
    phrases = Counter()
    for line in lines:
        words = WORDS.findall(line.lower())
        for i, word in enumerate(words):
            if len(word)<3 or word in exclude:
                continue
            if i and words[i-1] not in exclude and len(words[i-1])>=3:
                phrase = words[i-1]+" "+word
                if phrase in line.lower() and len(phrase)<=50:
                    phrases[phrase] += 2 if len(line)<65 else 1
    candidates = []
    if matches and not narrative:
        for hint in matches[0][2].split('|'):
            if hint.lower() in text.lower():
                candidates.append(hint)
    if narrative or (categories and categories[0].startswith("Fiction")):
        rules = [
            (("grandfather","grandmother","grandparents"),"grandparent and grandchild"),
            (("brother","sister"),"sibling relationships"),
            (("library","bookstore"),"library stories"),
            (("magic","magical","enchanted","wizard","spell"),"magical adventures"),
            (("journey","quest","adventure"),"adventure stories for kids" if children else "fictional journeys"),
            (("brave","courage","bravery","courageous"),"stories about courage"),
            (("village","villagers"),"village life"),
            (("friends","friendship"),"stories about friendship"),
            (("boats","fishing","sailor"),"life on the water"),
            (("animal","animals","rabbit","moth","fox"),"animal characters"),
            (("forest","woodland","woods"),"woodland stories"),
            (("marsh","wetlands"),"wetland adventures"),
            (("detective","mystery"),"mystery stories")
        ]
        candidates.extend(label for words,label in rules if any(tokens[w] for w in words))
        if children and "adventure stories for kids" in candidates:
            categories.append("Children’s Books / Action & Adventure")
        if children and "grandparent and grandchild" in candidates:
            categories.append("Children’s Books / Family Life")
        if children:
            candidates.append("children’s short stories" if "short" in title.lower() else "children’s fiction")
        else:
            candidates += [p for p,_ in phrases.most_common(40) if not p.split()[0].endswith("ing")]
    else:
        candidates += [p for p,n in phrases.most_common(60) if n>1]
        candidates += [p for p,_ in phrases.most_common(40)]
        candidates += [w for w,n in tokens.most_common(100) if w not in exclude and len(w)>3]
    keywords = []
    for phrase in candidates:
        if any(set(phrase.lower().split()) & set(k.lower().split()) for k in keywords):
            continue
        keywords.append(phrase)
        if len(keywords)==7:
            break

    # Prefer a short narrative hook from the opening. For textbooks use real section titles.
    sections = []
    for line in lines:
        m = re.match(r"^(?:unit\s+[ivx\d]+|chapter\s+\d+|\d+\.\d+)\s*[:. –-]+(.{4,72})$",line,re.I)
        if m and '...' not in line and m[1] not in sections:
            sections.append(m[1])
    intro = []
    for sentence in re.split(r'(?<=[.!?])\s+', ' '.join(x for x in lines[:100] if len(x)>40)):
        if 38 <= len(sentence) <= 260 and re.match(r'^[A-Z]',sentence) and sentence.endswith(('.','!','?')) and not re.search(r'©|copyright|https?://|\.\.\.',sentence,re.I):
            intro.append(sentence)
        if (len(intro)>=2 and len(" ".join(intro))>140) or len(intro)==3 or sum(map(len,intro))>300:
            break
    if matches and matches[0][0]>=4 and not matches[0][1].startswith("Fiction") and len(keywords)>=3:
        subjects = [hint for hint in matches[0][2].split('|') if hint.lower() in text.lower()]
    else:
        subjects = []
    if narrative:
        opening = re.sub(r"\s+", " ", text[:3500]).strip()
        opening = re.sub(r"^(?i:chapter)\s+\d+[:. ]+.*?(?=[A-Z][a-z]+ (?:was|is|had|lived|stood|sat|walked) )", "", opening, count=1)
        sentences = [x for x in re.split(r"(?<=[.!?])\s+",opening) if 15<=len(x)<=275 and x.endswith((".","!","?"))]
        description = " ".join(sentences[:3]) if sentences else " ".join(intro)
    elif len(subjects)>=3:
        description = (f"{title} covers {subjects[0]}, {subjects[1]} and {subjects[2]}."
                       + (" Readers can also explore " + " and ".join(subjects[3:5]) + "." if len(subjects)>3 else ""))
    elif len(sections)>=3:
        a,b,c = [sections[i].strip(' .') for i in (0,len(sections)//2,-1)]
        description = f"{title} covers topics including {a}, {b} and {c}."
    else:
        description = ' '.join(intro)
    if not description and keywords:
        description = f"{title} explores " + ", ".join(keywords[:3]) + "."
    return dict(description=description, keywords=keywords, categories=categories, sparse=False)
