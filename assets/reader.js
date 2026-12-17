// Read just the needed entries from our own in-memory EbookLib ZIP output.
// The producer writes local headers with known sizes (no ZIP64 or descriptors).
async function entries(url) {
  const bytes = await (await fetch(url)).arrayBuffer();
  const view = new DataView(bytes);
  const decoder = new TextDecoder();
  const files = new Map();
  let pos = 0;
  while (view.getUint32(pos, true) === 0x04034b50) {
    const method = view.getUint16(pos + 8, true);
    const size = view.getUint32(pos + 18, true);
    const length = view.getUint16(pos + 26, true);
    const name = decoder.decode(new Uint8Array(bytes, pos + 30, length));
    const start = pos + 30 + length + view.getUint16(pos + 28, true);
    files.set(name, () => {
      const part = new Blob([new Uint8Array(bytes, start, size)]);
      return new Response(method === 8 ? part.stream().pipeThrough(new DecompressionStream("deflate-raw")) : part);
    });
    pos = start + size;
  }
  return files;
}

const el = id => document.getElementById(id);
const dialog = el("reader"), paper = el("paper");
let files, fixed, count, chapter, column, columns, busy, session = 0;
const images = new Map();

async function picture(path) {
  if (!images.has(path)) {
    const id = session;
    const data = await files.get("EPUB/" + path)().arrayBuffer();
    if (id !== session) throw new Error("Closed");
    images.set(path, URL.createObjectURL(new Blob([data], {type:"image/jpeg"})));
  }
  return images.get(path);
}

function controls() {
  el("previous").disabled = busy || (chapter === 1 && column === 0);
  el("next").disabled = busy || (chapter === count && column === columns - 1);
  el("location").textContent = fixed ? `Page ${chapter} of ${count}` :
    `Chapter ${chapter} of ${count} · ${column+1}/${columns}`;
}

async function loadLeaf(index) {
  const leaf = document.createElement("div");
  leaf.className = "leaf";
  if (fixed) {
    const img = new Image();
    img.alt = "Page " + index;
    img.src = await picture(index + ".jpg");
    await img.decode();
    leaf.append(img);
  } else {
    const html = await files.get(`EPUB/chapter_${index}.xhtml`)().text();
    const doc = new DOMParser().parseFromString(html, "application/xhtml+xml");
    const prose = document.createElement("div");
    prose.className = "prose";
    // Only the escaped chapter content from Pocket Press is rendered here.
    for (const img of doc.querySelectorAll("img")) {
      img.setAttribute("src", await picture(img.getAttribute("src")));
    }
    prose.append(...Array.from(doc.querySelector("body").children));
    leaf.append(prose);
    await Promise.all([...prose.querySelectorAll("img")].map(img => img.decode()));
  }
  return leaf;
}

function position(leaf, target) {
  const prose = leaf.firstElementChild;
  columns = fixed ? 1 : Math.max(1, Math.round(prose.scrollWidth / prose.clientWidth));
  column = Math.min(target, columns - 1);
  if (!fixed) prose.style.transform = `translateX(-${column * 100}%)`;
}

async function turn(direction) {
  if (busy || !dialog.open) return;
  const id = session;
  busy = true;
  controls();
  try {
    const old = paper.firstElementChild;
    if (!direction) {
      const archive = await entries(el("download-epub").href);
      if (id !== session) return;
      files = archive;
      fixed = files.has("EPUB/page-1.xhtml");
      count = [...files.keys()].filter(k => /^EPUB\/(page-|chapter_)\d+\.xhtml$/.test(k)).length;
    }
    let target = column + direction, index = chapter;
    if (target < 0) { index--; target = Infinity; }
    if (target >= columns && direction > 0) { index++; target = 0; }
    if (index < 1 || index > count) return;
    const leaf = direction && index === chapter ? old.cloneNode(true) : await loadLeaf(index);
    if (id !== session) return;
    chapter = index;
    paper.append(leaf);
    position(leaf, target);
    if (direction && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const moving = direction > 0 ? old : leaf;
      moving.style.zIndex = "1";
      await moving.animate([{transform:"rotateY(0)",filter:"brightness(1)"},
        {transform:"rotateY(-95deg)",filter:"brightness(.65)"}],
        {duration:420,easing:"ease-in-out",direction:direction > 0 ? "normal" : "reverse"}).finished;
      leaf.style.zIndex = "";
    }
    old?.remove();
    if (fixed && id === session) {
      for (const [key, url] of images) {
        if (key !== chapter + ".jpg") {
          URL.revokeObjectURL(url);
          images.delete(key);
        }
      }
    }
  } catch {
    if (id === session) {
      dialog.close();
      el("error").textContent = "Preview unavailable. You can still download your EPUB.";
      el("error").hidden = false;
      el("error").scrollIntoView({block:"nearest"});
    }
  } finally {
    if (id === session) { busy = false; controls(); }
  }
}

el("flip").onclick = () => {
  chapter = columns = count = 1;
  column = 0;
  dialog.showModal();
  turn(0);
};
el("previous").onclick = () => turn(-1);
el("next").onclick = () => turn(1);
el("close-reader").onclick = () => dialog.close();
dialog.onclose = () => {
  session++;
  busy = false;
  files = null;
  paper.replaceChildren();
  images.forEach(url => URL.revokeObjectURL(url));
  images.clear();
};
dialog.onkeydown = e => {
  if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
    e.preventDefault();
    turn(e.key === "ArrowLeft" ? -1 : 1);
  }
};
let startX;
paper.ontouchstart = e => { startX = e.touches[0].clientX; };
paper.ontouchend = e => {
  const delta = e.changedTouches[0].clientX - startX;
  if (Math.abs(delta) > 45) turn(delta < 0 ? 1 : -1);
};
new ResizeObserver(() => {
  if (!busy && dialog.open && paper.firstElementChild) {
    position(paper.firstElementChild, column);
    controls();
  }
}).observe(paper);
