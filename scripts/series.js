/* Render-only composition. No transient state or external requests on seek. */
(() => {
  "use strict";
  const {duration, events} = window.productionTimeline;
  const {decisions, style} = window.seriesPlan;
  const main = document.querySelector("main");
  const spec = new Map(decisions.map(d => [d.id, d]));
  const add = (parent, tag, value, cls) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (value !== undefined) el.textContent = value;
    parent.append(el);
    return el;
  };
  function plot(root, data) {
    const values = data.points.map(p => p[1]);
    const min = Math.min(...values), max = Math.max(...values);
    const row = add(root, "div", undefined, "plot");
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 100 100");
    svg.setAttribute("preserveAspectRatio","none");
    root.append(svg);
    const labels = add(root, "div", undefined, "plot");
    const line = document.createElementNS(svg.namespaceURI,"polyline");
    line.setAttribute("points", data.points.map(([label,value],i) => {
      add(row,"span", value + data.unit);
      add(labels,"span", label);
      return [(i+.5)*100/values.length, max===min ? 50 : 92-84*(value-min)/(max-min)].join(",");
    }).join(" "));
    for (const [key,value] of Object.entries({fill:"none",stroke:"currentColor",
          "stroke-width":Math.max(2,Math.min(...style.canvas)*.006),
          "vector-effect":"non-scaling-stroke",pathLength:1,"stroke-dasharray":"1 1"})) {
      line.setAttribute(key,value);
    }
    svg.append(line);
  }
  function draw(event) {
    const v = event.visual;
    const {component:kind,data,image} = spec.get(event.id);
    const el = add(main,"section",undefined,kind);
    el.dataset.id = event.id;
    if (["headline","definition","reveal"].includes(kind)) add(el,"i",undefined,"rule");
    if (kind==="question" || kind==="quote") add(el,"b",kind==="quote" ? "“" : "?");
    add(el,"h1",v.title);
    if (kind==="focus") add(el,"i");
    if (v.body) add(el,"p",v.body);
    if (kind==="comparison" || kind==="flow") {
      const group = add(el,"div",undefined,"columns");
      v.items.forEach((item,i) => {
        if (i && kind==="flow") add(group,"b","→");
        add(group,"p",item);
      });
    } else if (v.items) {
      const markers = {checklist:"✓",chronology:"●",summary:"—"};
      v.items.forEach((item,i) => {
        const row = add(el,"div",undefined,"row");
        add(row,"b",markers[kind] || String(i+1).padStart(2,"0"));
        add(row,"span",item);
      });
    }
    if (kind==="evidence") add(el,"img").src = image;
    if (kind==="metric") {
      const [label,value] = data.points[0];
      add(el,"b",value+data.unit);
      add(el,"span",label);
    }
    if (kind==="line") plot(el,data);
    if (kind==="bars" || kind==="table") {
      const max = Math.max(...data.points.map(p=>p[1]));
      data.points.forEach(([label,value]) => {
        const row = add(el,"div",undefined,"row");
        add(row,"span",label);
        if (kind==="bars") {
          const track = add(row,"div",undefined,"track");
          add(track,"i").style.width = (max ? value/max*100 : 0)+"%";
        }
        add(row,"b",value+data.unit);
      });
    }
    if (v.source || data) add(el,"small", v.source || data.source);
    return el;
  }
  const slides = events.filter(e=>e.visual).map(e=>[e,draw(e)]);
  const caps = events.filter(e=>e.caption).map(e=>{
    const footer = add(main,"footer");
    footer.dataset.id = e.id;
    add(footer,"div",e.caption);
    return [e,footer];
  });
  function paint(time) {
    // GSAP rounds tween values. Restore frame boundaries for half-open events.
    if (Math.abs(time*30-Math.round(time*30)) < .0001) time = Math.round(time*30)/30;
    for (const [e,el] of caps) el.hidden = time < e.start || time >= e.end;
    for (const [e,el] of slides) {
      el.hidden = time < e.start || time >= e.end;
      if (el.hidden) continue;
      const seconds = spec.get(e.id).motion;
      const left = seconds ? Math.pow(1-Math.min(1,(time-e.start)/seconds),3) : 0;
      el.querySelectorAll("i").forEach(i=>i.style.transform = "scaleX("+(1-left*.86)+")");
      el.querySelectorAll("polyline").forEach(p=>p.style.strokeDashoffset = left*.86);
      el.querySelectorAll("p,b,h1,.row,img").forEach((node,i)=>{
        if (node.closest(".row") && node.tagName==="B") return;
        node.style.translate = "0 "+(.14*left*(1+i%3*.18))+"em";
      });
    }
  }
  // A GSAP property setter also fires during suppressed-event seek.
  const state = {get t(){return 0;}, set t(value){paint(value);}};
  const tl = gsap.timeline({paused:true});
  tl.to(state,{t:duration,duration,ease:"none",lazy:false},0);
  window.__timelines = {main:tl};
  paint(0);
})();
