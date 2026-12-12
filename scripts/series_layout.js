async () => {
  await document.fonts.ready;
  await Promise.all([...document.images].map(img=>img.decode()));
  const {events,duration} = window.productionTimeline;
  if (gsap.version !== "3.14.2") throw Error("GSAP 3.14.2 required");
  const tl = window.__timelines.main;
  const times = new Set([0]);
  for (const e of events) {
    times.add(Math.ceil(e.start*30-1e-8)/30);
    times.add(Math.floor((e.start+e.end)*15)/30);
    times.add((Math.ceil(e.end*30-1e-8)-1)/30);
  }
  const seen = new Set();
  for (const time of [...times].sort((a,b)=>b-a)) {
    if (time<0 || time>=duration) throw Error("time outside duration");
    tl.seek(time);
    const visible = [...document.querySelectorAll("section:not([hidden]),footer:not([hidden])")];
    const target = events.filter(e=>e.start<=time && time<e.end && (e.caption||e.visual));
    const expected = target.flatMap(e=>[e.visual,e.caption].filter(Boolean).map(()=>e.id));
    if (JSON.stringify(visible.map(e=>e.dataset.id).sort()) !== JSON.stringify(expected.sort())) {
      throw Error("seek mismatch at "+time);
    }
    for (const root of visible) {
      const id = root.dataset.id;
      seen.add(id);
      const box = root.getBoundingClientRect();
      const outside = r => r.left < box.left-1 || r.right > box.right+1 ||
                           r.top < box.top-1 || r.bottom > box.bottom+1;
      const nodes = [...root.querySelectorAll("*")].filter(n=>n.childElementCount===0);
      for (const node of nodes) {
        if (outside(node.getBoundingClientRect())) throw Error(id+" out of safe area");
        if (node.scrollWidth>node.clientWidth+1 && node.clientWidth) throw Error(id+" horizontal overflow");
        if (!node.textContent) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const rects = [...range.getClientRects()];
        if (!rects.length || rects.some(outside)) throw Error(id+" text overflow");
        if (root.tagName==="FOOTER" && new Set(rects.map(r=>Math.round(r.top))).size>2) throw Error(id+" caption exceeds two lines");
      }
    }
  }
  if (seen.size!==events.length) throw Error("event has no display frame");
  return {events:seen.size, samples:times.size};
}
