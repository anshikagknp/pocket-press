// Store already-compressed EPUB and JPEG bytes once. ZIP names are ASCII, text is UTF-8.
const encoder = new TextEncoder();
const crcTable = Uint32Array.from({length:256}, (_, n) => {
  for (let i=0; i<8; i++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
  return n;
});

export function zip(files) {
  const parts = [], directory = [];
  const now = new Date();
  let offset = 0, size = 0;
  for (const [path, content] of Object.entries(files)) {
    const data = typeof content === "string" ? encoder.encode(content) : content;
    const name = encoder.encode(path);
    let crc = 0xffffffff;
    for (let i=0; i<data.length; i++) crc = crcTable[(crc ^ data[i]) & 255] ^ (crc >>> 8);
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true);
    local.setUint16(4, 20, true);
    local.setUint16(10, now.getHours()<<11 | now.getMinutes()<<5 | now.getSeconds()>>1, true);
    local.setUint16(12, (now.getFullYear()-1980)<<9 | (now.getMonth()+1)<<5 | now.getDate(), true);
    local.setUint32(14, ~crc, true);
    local.setUint32(18, data.length, true);
    local.setUint32(22, data.length, true);
    local.setUint16(26, name.length, true);
    const central = new DataView(new ArrayBuffer(46));
    central.setUint32(0, 0x02014b50, true);
    central.setUint16(4, 20, true);
    new Uint8Array(central.buffer).set(new Uint8Array(local.buffer,4),6);
    central.setUint32(42, offset, true);
    parts.push(local, name, data);
    directory.push(central, name);
    offset += 30 + name.length + data.length;
    size += 46 + name.length;
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0,0x06054b50,true);
  end.setUint16(8,directory.length/2,true);
  end.setUint16(10,directory.length/2,true);
  end.setUint32(12,size,true);
  end.setUint32(16,offset,true);
  return new Blob([...parts,...directory,end],{type:"application/zip"});
}

const $ = id => document.getElementById(id);
const lines = id => $(id).value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
const tasks = [
  "Confirm the title, byline and manuscript match the cover.",
  "Check the description, keywords, categories and intended audience.",
  "Confirm publishing rights, territories and any AI-generated content.",
  "Upload the EPUB and cover. Check accessibility, DRM and the Kindle preview.",
  "Review the price, royalties and release settings before clicking Publish."
];

export function priceNote() {
  const india = $("store").value === "INR";
  const limits = india ? "₹49 / ₹69 / ₹99" : "$0.99 / $1.99 / $2.99";
  const range = india ? "₹99–₹599" : "$2.99–$12.99";
  $("price").max = india ? "10999" : "200";
  $("price-note").textContent = `At 35% royalties, minimums are ${limits} for files under 3 MB, 3 to under 10 MB, and 10 MB or more. The 70% range is ${range} if eligible. Confirm the converted size and terms in KDP.`;
}
$("store").onchange = () => { $("price").value = ""; priceNote(); };
priceNote();

export function validateListing() {
  const keywords = lines("keywords");
  if (keywords.length > 7 || keywords.some(k => k.length > 50))
    throw Error("Use up to seven keyword phrases, each 50 characters or fewer.");
  if (!$("description").value.trim()) throw Error("Add a description for your listing.");
  if (lines("categories").length > 3) throw Error("Choose up to three category ideas.");
}

function copy(text) {
  return navigator.clipboard.writeText(text).then(() => {
    $("clipboard-status").textContent = "Copied to clipboard.";
  }).catch(() => { $("clipboard-status").textContent = "Clipboard unavailable. Select the text to copy it."; });
}

export function publishingKit(epub, cover, fixed) {
  const fields = [
    ["Title", $("title").value.trim()], ["Author", $("author").value.trim()],
    ["Description", $("description").value.trim()],
    ...lines("keywords").map((value,i)=>[`Keyword ${i+1}`,value]),
    ...lines("categories").map((value,i)=>[`Category idea ${i+1}`,value]),
    ["Primary store", $("store").selectedOptions[0].textContent],
    ["Planned price", $("price").value ? $("store").value+" "+Number($("price").value).toFixed(2) : "Decide in KDP"]
  ];
  const listing = fields.map(([key,value])=>key+"\n"+value).join("\n\n");
  $("copy-fields").replaceChildren();
  $("clipboard-status").textContent="";
  for (const [key,value] of fields) {
    const row=document.createElement("div");
    row.className="copy-row";
    const name=document.createElement("strong"), text=document.createElement("span"), btn=document.createElement("button");
    name.textContent=key;
    text.textContent=value;
    btn.className="text-button";
    btn.textContent="Copy";
    btn.setAttribute("aria-label","Copy "+key);
    btn.onclick=()=>copy(value);
    row.append(name,text,btn);
    $("copy-fields").append(row);
  }
  $("copy").onclick=()=>copy(listing);
  $("tasks").replaceChildren();
  const update=()=>{ $("checked").textContent=`${$("tasks").querySelectorAll(":checked").length} of ${tasks.length} checked`; };
  for(const task of tasks){
    const label=document.createElement("label"), box=document.createElement("input");
    box.type="checkbox";
    box.onchange=update;
    label.append(box,task);
    $("tasks").append(label);
  }
  update();
  const checklist = [
    "Pocket Press · "+(fixed ? "Fixed layout" : "Reflowable")+" · English",
    "Open https://kdp.amazon.com/bookshelf and create a Kindle eBook.",
    ...tasks.map(t=>"[ ] "+t),
    $("price-note").textContent,
    "https://kdp.amazon.com/en_US/help/topic/G200634560",
    "After submitting, check Bookshelf for the In Review status."
  ].join("\n\n");
  return zip({"manuscript.epub":epub,"cover.jpg":cover,"listing.txt":listing,"checklist.txt":checklist});
}
