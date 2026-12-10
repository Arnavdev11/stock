/* StockLens Books page. Reads window.STOCKLENS_BOOKS (books-config.js) and draws one card per book. No network request, no storage, no tracking. */
(function(){
"use strict";
/* only books marked "published" are shown; a prepared edition (e.g. "draft") stays hidden until the author approves it */
var BOOKS=(Array.isArray(window.STOCKLENS_BOOKS)?window.STOCKLENS_BOOKS:[]).filter(function(b){return b&&b.publicationStatus==="published"});
function $(id){return document.getElementById(id)}
/* a link is used only when it is a real https:// address; an empty or odd value means "not available" */
function safeUrl(u){return typeof u==="string"&&/^https:\/\/[^\s"'<>]+$/i.test(u)?u:""}
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function money(b){return b.currency==="INR"?"₹"+Number(b.price):String(b.price)+" "+b.currency}
function btn(label,url,primary,disabledText){
  var a=el("a","bk-btn"+(primary?" pri":""),label);
  if(url){a.href=url;a.rel="noopener"}else{a.setAttribute("aria-disabled","true");a.setAttribute("role","link");a.removeAttribute("href");a.addEventListener("click",function(e){e.preventDefault()});if(disabledText)a.title=disabledText}
  return a}
function card(b){
  var c=el("article","bk-card");c.id="book-"+b.id;c.setAttribute("data-book",b.id);
  var img=el("img","bk-cover");img.src=b.cover;img.alt=b.coverAlt||b.title;img.width=1600;img.height=2560;img.decoding="async";
  c.appendChild(img);
  var body=el("div","bk-body");
  body.appendChild(el("h2",null,b.title));
  if(b.subtitle)body.appendChild(el("p","bk-sub",b.subtitle));
  body.appendChild(el("p","bk-author","Author: "+b.author));
  if(b.description)body.appendChild(el("p","bk-desc",b.description));
  var dl=el("dl","bk-meta");
  [["Language",b.language],["Format",b.format],["Category",b.category]].forEach(function(p){if(!p[1])return;var d=el("div");d.appendChild(el("dt",null,p[0]));d.appendChild(el("dd",null,p[1]));dl.appendChild(d)});
  if(b.structure){var s=b.structure,d=el("div");d.appendChild(el("dt",null,"Book structure"));d.appendChild(el("dd",null,s.parts+" Parts · "+s.chapters+" Chapters · "+s.appendices+" Appendices"));dl.appendChild(d)}
  body.appendChild(dl);
  var pay=safeUrl(b.payhipUrl),ama=safeUrl(b.amazonKindleUrl),smp=safeUrl(b.sampleUrl),site=safeUrl(b.officialSiteUrl),pb=safeUrl(b.paperbackUrl);
  if(b.price!=null&&b.price!==""){body.appendChild(el("p","bk-price",money(b)));if(b.priceNote)body.appendChild(el("p","bk-hint",b.priceNote+(ama?"":"")))}
  var act=el("div","bk-actions");
  act.appendChild(btn((b.price!=null&&b.price!=="")?"Buy eBook – "+money(b):"Buy eBook",pay,true,"Link not available yet"));
  act.appendChild(btn("Buy on Amazon Kindle",ama,false,"Not yet available on Amazon Kindle"));
  act.appendChild(btn("Read Free Sample",smp,false,"Sample not available yet"));
  var more=el("button","bk-btn","View Book Details");more.type="button";more.setAttribute("aria-expanded","false");more.setAttribute("aria-controls","details-"+b.id);
  act.appendChild(more);
  if(site)act.appendChild(btn("Visit Official Book Website",site,false));
  if(pb)act.appendChild(btn("Buy Paperback",pb,false));
  body.appendChild(act);
  if(!ama)body.appendChild(el("p","bk-hint","Amazon Kindle edition: not yet available. The Payhip eBook is the available edition."));
  var det=el("div","bk-details");det.id="details-"+b.id;det.hidden=true;
  det.appendChild(el("h3",null,"What readers will learn"));
  if(b.structure){var ul=el("ul","bk-struct");[[b.structure.parts,"Parts"],[b.structure.chapters,"Chapters"],[b.structure.appendices,"Appendices"]].forEach(function(p){ul.appendChild(el("li",null,p[0]+" "+p[1]))});det.appendChild(ul)}
  if(Array.isArray(b.topics)&&b.topics.length){var t=el("ul","bk-topics");b.topics.forEach(function(x){t.appendChild(el("li",null,x))});det.appendChild(t)}
  det.appendChild(el("p","bk-hint","This is a summary of topics only. The full book is available as a paid eBook."));
  body.appendChild(det);
  more.addEventListener("click",function(){var open=det.hidden;det.hidden=!open;more.setAttribute("aria-expanded",String(open));more.textContent=open?"Hide Book Details":"View Book Details"});
  c.appendChild(body);return c}
var Q="",CAT="";
function match(b){
  var q=Q.trim().toLowerCase();
  if(CAT&&b.category!==CAT)return false;
  if(!q)return true;
  return String(b.title+" "+(b.subtitle||"")+" "+b.author).toLowerCase().indexOf(q)>=0}
function draw(){
  var host=$("bookList");if(!host)return;
  var open={};[].forEach.call(host.querySelectorAll(".bk-details"),function(d){if(!d.hidden)open[d.id]=1});
  host.textContent="";
  var shown=BOOKS.filter(match);
  shown.forEach(function(b){var c=card(b);host.appendChild(c);var d=c.querySelector(".bk-details");if(open[d.id]){d.hidden=false;var m=c.querySelector("button.bk-btn");m.setAttribute("aria-expanded","true");m.textContent="Hide Book Details"}});
  $("bkEmpty").hidden=shown.length>0}
function tools(){
  var cats=[];BOOKS.forEach(function(b){if(b.category&&cats.indexOf(b.category)<0)cats.push(b.category)});
  if(BOOKS.length<2)return;                 /* the filters appear once there is more than one book */
  $("bkTools").hidden=false;
  var sel=$("bkCategory");cats.forEach(function(c){var o=document.createElement("option");o.value=c;o.textContent=c;sel.appendChild(o)});
  $("bkQuery").addEventListener("input",function(e){Q=e.target.value;draw()});
  sel.addEventListener("change",function(e){CAT=e.target.value;draw()})}
/* the bar: menu toggle on narrow screens, and the company box takes you to the existing stock page */
function bar(){
  var bar=$("globalBar"),t=$("gbToggle");
  if(t&&bar)t.addEventListener("click",function(){var o=bar.hasAttribute("data-open");if(o){bar.removeAttribute("data-open");t.setAttribute("aria-expanded","false")}else{bar.setAttribute("data-open","1");t.setAttribute("aria-expanded","true")}});
  document.addEventListener("keydown",function(e){if(e.key==="Escape"&&bar){bar.removeAttribute("data-open");if(t)t.setAttribute("aria-expanded","false")}});
  var f=$("bkSearchForm");
  if(f)f.addEventListener("submit",function(e){e.preventDefault();var s=String($("bkSymbol").value||"").trim().toUpperCase();
    if(/^(?=.*[A-Z])[A-Z0-9&._-]{1,20}$/.test(s))window.location.href="../#stock="+encodeURIComponent(s);else window.location.href="../"})}
bar();tools();draw();
window.SLBooks={safeUrl:safeUrl,match:match,card:card,BOOKS:BOOKS};
})();
