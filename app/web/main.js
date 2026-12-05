(function source(){
"use strict";
const screenList = [
      {group:'Customer storefront',id:'home',title:'Storefront — Home',desc:'Primary customer entry and product discovery.'},
      {group:'Customer storefront',id:'categories',title:'Storefront — Category directory',desc:'Visual category entry points matching the reference structure.'},
      {group:'Customer storefront',id:'listing',title:'Storefront — Product listing',desc:'Filtering, sorting, sale pricing and fast basket actions.'},
      {group:'Customer storefront',id:'search',title:'Storefront — Search results',desc:'Product-led search with clear results and filters.'},
      {group:'Customer storefront',id:'product',title:'Storefront — Product details',desc:'Gallery, variants, tax prices, inventory and specifications.'},
      {group:'Purchase journey',id:'cart',title:'Purchase — Basket',desc:'Editable basket and delivery summary.'},
      {group:'Purchase journey',id:'checkout',title:'Purchase — Delivery details',desc:'Internal checkout with address and delivery selection.'},
      {group:'Purchase journey',id:'payment',title:'Purchase — Payment boundary',desc:'Prepared embedded payment slot; provider intentionally absent.'},
      {group:'Customer account',id:'auth',title:'Account — Sign in and registration',desc:'Customer access without leaving the shop.'},
      {group:'Customer account',id:'account',title:'Account — Dashboard',desc:'Orders, saved addresses and account summary.'},
      {group:'Customer account',id:'orders',title:'Account — Order history',desc:'Current and historical purchases.'},
      {group:'Customer account',id:'tracking',title:'Account — Order tracking',desc:'Shipment progress inside the customer account.'},
      {group:'E-commerce features',num:13,id:'cms-dashboard',title:'E-commerce — Dashboard',desc:'Sales, customer, catalogue and stock overview.'},
      {group:'E-commerce features',num:18,id:'cms-orders',title:'E-commerce — Orders',desc:'Order fulfilment and honest payment status.'},
      {group:'Matching CMS',num:14,id:'cms-editor',title:'CMS — Visual page editor',desc:'Simplified homepage content and image editing beside the live page.'},
      {group:'Matching CMS',num:15,id:'cms-products',title:'CMS — Products',desc:'Catalogue search, stock and publishing controls.'},
      {group:'Matching CMS',num:16,id:'cms-product-edit',title:'CMS — Product editor',desc:'Product data, images, variants, tax and specifications.'},
      {group:'Matching CMS',num:17,id:'cms-media',title:'CMS — Media library',desc:'Product images, banners and downloadable manuals.'},
      {group:'Matching CMS',num:19,id:'cms-navigation',title:'CMS — Navigation editor',desc:'Customer navigation and category hierarchy.'},
      {group:'Matching CMS',num:20,id:'cms-settings',title:'CMS — Store settings',desc:'Brand, contact, tax and delivery configuration.'}
    ];
const API=window.SteelmateAPI;
const S={catalog:{products:[],categories:[],settings:{company:"Steelmate",tax:20,standard:495,express:795},homepage:{},navigation:[],support:{}},user:null,admin:null,orders:[],adminOrders:[],screen:"home",device:"desktop",cart:[],quote:null,quoteError:"",method:"standard",delivery:{},category:null,sale:false,inStock:false,maxPrice:null,sort:"name",query:"",cmsQuery:"",selected:null,editId:null,orderId:null,navDraft:null,supportPage:"",paymentConfig:{enabled:false,mode:"test"},paymentSettings:null,paymentSession:null,paymentOrderId:null,paymentKey:null,checkoutKey:null};
try{const saved=JSON.parse(localStorage.getItem("steelmate-basket")||"[]");if(Array.isArray(saved))S.cart=saved.filter(x=>Number.isSafeInteger(x.id)&&x.id>0&&Number.isSafeInteger(x.qty)&&x.qty>0&&x.qty<=10000).slice(0,100);}catch{}
const reviewMode=new URLSearchParams(location.search).get("review")==="1";
document.body.classList.toggle("live-shop",!reviewMode);
const viewportDevice=()=>innerWidth<=600?"mobile":innerWidth<=900?"tablet":"desktop";
if(!reviewMode){S.device=viewportDevice();document.getElementById("deviceStage").className="device-stage "+S.device;}
const V=window.SteelmateViews(S);
const el=id=>document.getElementById(id);
let busy=false,timer;
function toast(message){const node=el("toast");node.textContent=message;node.classList.add("show");clearTimeout(timer);timer=setTimeout(()=>node.classList.remove("show"),4500);}
function saveCart(){try{localStorage.setItem("steelmate-basket",JSON.stringify(S.cart));}catch{}}
function render(){
const meta=screenList.find(x=>x.id===S.screen),idx=screenList.indexOf(meta);
el("screenTitle").textContent=meta?.title|| (S.screen==="support"?S.supportPage:S.screen==="cms-payments"?"Payment API integration":S.screen==="payment-return"?"Sandbox payment status":"Account details");
el("screenDesc").textContent=meta?.desc||"";
el("screenCount").textContent=meta?String(meta.num??idx+1).padStart(2,"0")+" / 20":"";
let group="";
el("screenNav").innerHTML=screenList.map((x,i)=>{let prefix="";if(x.group!==group){group=x.group;prefix='<div class="nav-group">'+V.escape(group)+'</div>';}return prefix+`<button class="screen-link ${S.screen===x.id?"active":""}" data-route="${x.id}"><span>${String(x.num??i+1).padStart(2,"0")}</span><span>${V.escape(x.title.split(" — ")[1])}</span></button>`;}).join("");
if(S.screen.startsWith("cms-")&&S.device!=="desktop"){el("screen").innerHTML='<div class="desktop-only"><div class="desktop-only-card"><h2>CMS is desktop only</h2><button class="btn yellow" data-switch-device="desktop">Switch to desktop view</button></div></div>';return;}
if(S.screen.startsWith("cms-")&&S.user?.role!=="admin"){el("screen").innerHTML='<div class="desktop-only"><div class="desktop-only-card"><h2>Administrator sign-in required</h2><button class="btn yellow" data-route="auth">Sign in</button></div></div>';return;}
el("screen").innerHTML=V[S.screen]();
}
async function refresh(){S.paymentConfig=await API.request("/payments/config");S.catalog=await API.request("/catalog");if(S.user?.role==="admin"){S.admin=await API.request("/admin/catalog");}else S.admin=null;}
async function quote(){S.quote=null;S.quoteError="";if(!S.cart.length)return;try{S.quote=await API.request("/quote","POST",{cart:S.cart,method:S.method});}catch(err){S.quoteError=err.message;}}
async function go(id,options={},changeHash=true){
if(!Object.hasOwn(V,id)||id==="escape")return;
if(["account","orders","tracking","account-edit","payment-return"].includes(id)&&!S.user){S.afterLogin=id;if(id==="payment-return")S.pendingPaymentSession=options.session;id="auth";}
if(id==="listing"){S.category=options.category?Number(options.category):null;S.sale=options.sale==="1";S.query="";S.inStock=false;S.maxPrice=null;}
if(id==="product"){const next=options.id?Number(options.id):S.selected||S.catalog.products[0]?.id;if(next!==S.selected){S.variantId=null;S.selectedImage=null;}S.selected=next;}
if(id==="cms-product-edit"){S.editId=options.new?null:options.id?Number(options.id):S.editId;}
if(id==="payment-return"){const sid=options.session||S.pendingPaymentSession||S.paymentSession?.id;S.pendingPaymentSession=null;if(sid&&S.user)S.paymentSession=await API.request("/payments/sessions/"+sid);}
if(id==="cms-payments"&&S.user?.role==="admin")S.paymentSettings=await API.request("/admin/payments");
if(id==="tracking")S.orderId=options.id?Number(options.id):S.orderId;
if(id.startsWith("cms-")&&S.user?.role==="admin"){S.admin=await API.request("/admin/catalog");if(["cms-dashboard","cms-orders"].includes(id))S.adminOrders=await API.request("/admin/orders");if(id==="cms-navigation")S.navDraft=null;if(id==="cms-customers")S.customers=await API.request("/admin/customers");}
if(["account","orders","tracking"].includes(id)&&S.user)S.orders=await API.request("/orders");
if(["cart","checkout","payment"].includes(id))await quote();
S.screen=id;
if(changeHash){const params=new URLSearchParams();if(id==="product"&&S.selected)params.set("id",S.selected);if(id==="listing"&&S.category)params.set("category",S.category);if(id==="listing"&&S.sale)params.set("sale","1");if(id==="search"&&S.query)params.set("query",S.query);if(id==="tracking"&&S.orderId)params.set("id",S.orderId);if(id==="payment-return"&&S.paymentSession)params.set("session",S.paymentSession.id);const hash="#"+id+(params.size?"?"+params:"");if(location.hash!==hash)history.pushState(null,"",hash);}
render();el("screen").scrollTop=0;
}
async function run(fn){if(busy)return;busy=true;try{await fn();}catch(err){toast(err.message||"Unable to complete request");}finally{busy=false;}}
function cartAdd(id,qty,variantId=null){
const p=S.catalog.products.find(x=>x.id===id),variants=p?.variants||[];
const item=variantId?variants.find(v=>v.id===variantId):variants.length?null:p;
if(!item||!Number.isSafeInteger(qty)||qty<1)throw Error("Choose a valid product and quantity");
const line=S.cart.find(x=>x.id===id&&(x.variant_id||null)===variantId);const total=(line?.qty||0)+qty;
if(total>item.stock)throw Error("Not enough stock available");
if(line)line.qty=total;else S.cart.push({id,variant_id:variantId,qty});saveCart();toast("Added to basket");render();
}
const num=(v)=>Number(v);
const pence=v=>{const s=String(v??"");if(!/^\d+(\.\d{1,2})?$/.test(s))throw Error("Use a valid price with at most two decimal places");const n=Math.round(Number(s)*100);if(!Number.isSafeInteger(n))throw Error("Invalid price");return n;};
const nullable=v=>v===""||v==null?null:Number(v);
async function adminSave(path,data,method="POST"){await API.request("/admin"+path,method,data);await refresh();render();toast("Saved successfully");}
document.addEventListener("click",event=>{
const b=event.target.closest("[data-route],[data-action],[data-device],[data-switch-device]");
if(!b||b.disabled)return;event.preventDefault();
run(async()=>{
if(b.dataset.device||b.dataset.switchDevice){S.device=b.dataset.device||b.dataset.switchDevice;document.querySelectorAll("[data-device]").forEach(x=>x.classList.toggle("active",x.dataset.device===S.device));el("deviceStage").className="device-stage "+S.device;render();return;}
if(b.dataset.route){await go(b.dataset.route,b.dataset);return;}
if(b.dataset.action==="payment-test"){const result=await API.request("/admin/payments/test","POST");toast(result.message);return;}
if(b.dataset.action==="payment-start"){
 if(!S.paymentOrderId){S.checkoutKey ||= crypto.randomUUID();const order=await API.request("/orders","POST",{cart:S.cart,method:S.method,delivery:S.delivery,idempotency_key:S.checkoutKey});S.paymentOrderId=order.id;S.cart=[];saveCart();}
 S.paymentKey ||= crypto.randomUUID();
 S.paymentSession=await API.request("/payments/sessions","POST",{order_id:S.paymentOrderId},{"Idempotency-Key":S.paymentKey});
 S.checkoutKey=null;await go("payment-return",{session:S.paymentSession.id});return;
}
if(b.dataset.action==="payment-resume"){S.paymentSession=await API.request("/payments/sessions/"+b.dataset.session);await go("payment-return",{session:S.paymentSession.id});return;}
if(b.dataset.action==="payment-retry"){S.paymentOrderId=Number(b.dataset.id);S.paymentKey=crypto.randomUUID();S.paymentSession=null;await go("payment");return;}
if(b.dataset.action==="payment-create-retry"){S.paymentSession=await API.request("/payments/sessions/"+S.paymentSession.id+"/retry","POST");render();return;}
if(b.dataset.action==="payment-poll"){S.paymentSession=await API.request("/payments/sessions/"+S.paymentSession.id);render();return;}
if(b.dataset.action==="payment-simulate"){S.paymentSession=await API.request("/payments/sessions/"+S.paymentSession.id+"/simulate","POST",{status:b.dataset.status});render();return;}
const id=Number(b.dataset.id), index=Number(b.dataset.index),act=b.dataset.action;
if(act==="add"){S.paymentOrderId=null;S.paymentKey=null;S.checkoutKey=null;cartAdd(id,1);return;}
if(act==="image-select"){S.selectedImage=id;render();return;}
if(act==="quantity"||act==="remove"){const variantId=nullable(b.dataset.variant),matches=x=>x.id===id&&(x.variant_id||null)===variantId,line=S.cart.find(matches);if(!line)return;if(act==="remove"||line.qty+Number(b.dataset.delta)<=0){S.cart=S.cart.filter(x=>!matches(x));}else{const qty=line.qty+Number(b.dataset.delta),p=S.catalog.products.find(x=>x.id===id),item=variantId?p?.variants?.find(v=>v.id===variantId):p;if(!item||qty>item.stock)throw Error("Insufficient stock");line.qty=qty;}saveCart();await quote();render();return;}
if(act==="support"){S.supportPage=b.dataset.page;await go("support");return;}
if(act==="account-edit"){await go("account-edit");return;}
if(act==="forgot"){await go("forgot");return;}
if(act==="edit-category"||act==="clear-category"){S.categoryEdit=act==="edit-category"?id:null;render();return;}
if(act==="logout"){await API.request("/logout","POST");S.user=null;S.admin=null;S.orders=[];S.adminOrders=[];S.delivery={};S.afterLogin=null;S.paymentSession=null;S.paymentOrderId=null;S.paymentKey=null;S.checkoutKey=null;await refresh();await go("home");toast("Signed out");return;}
if(act==="order"){b.disabled=true;S.checkoutKey ||= crypto.randomUUID();try{const order=await API.request("/orders","POST",{cart:S.cart,method:S.method,delivery:S.delivery,idempotency_key:S.checkoutKey});S.checkoutKey=null;S.cart=[];S.delivery={};saveCart();await go("tracking",{id:order.id});toast("Unpaid order saved");}finally{b.disabled=false;}return;}
if(act==="media-delete"){if(!confirm("Delete this unreferenced media?"))return;await adminSave("/media/"+id,{},"DELETE");return;}
if(act==="media-rename"){const name=prompt("Media name",b.dataset.name);if(name)await adminSave("/media/"+id,{name},"PUT");return;}
if(act==="delete-category"||act==="delete-product"){if(!confirm("Delete this record?"))return;await adminSave((act==="delete-category"?"/categories/":"/products/")+id,{},"DELETE");return;}
if(act==="cancel-order"){if(!confirm("Cancel this unpaid order?"))return;await API.request("/admin/orders/"+id+"/cancel","POST");await go("cms-orders");toast("Order cancelled");return;}
if(act.startsWith("nav-")){S.navDraft=[...(S.navDraft||S.admin.navigation)];if(act==="nav-add"&&!S.navDraft.includes(id))S.navDraft.push(id);if(act==="nav-remove")S.navDraft.splice(index,1);if(act==="nav-move"){const next=index+Number(b.dataset.delta);if(next>=0&&next<S.navDraft.length)[S.navDraft[index],S.navDraft[next]]=[S.navDraft[next],S.navDraft[index]];}if(act==="nav-save"){await adminSave("/config/navigation",{categories:S.navDraft},"PUT");S.navDraft=null;}render();return;}
if(act==="export"){const rows=[["Order","Created","Payment","Fulfilment","Total pence"],...S.adminOrders.filter(o=>(!S.orderFilter||o.fulfilment===S.orderFilter)&&(!S.orderQuery||[o.id,o.delivery.email,o.delivery.name].join(" ").toLowerCase().includes(S.orderQuery.toLowerCase()))).map(o=>[o.id,o.created,o.payment_state||o.payment,o.fulfilment,o.total])];const url=URL.createObjectURL(new Blob([rows.map(r=>r.map(x=>'"'+String(x).replaceAll('"','""')+'"').join(",")).join("\r\n")],{type:"text/csv"}));const a=document.createElement("a");a.href=url;a.download="steelmate-orders.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
});
});
document.addEventListener("submit",event=>{
const form=event.target.closest("[data-form]");if(!form)return;event.preventDefault();
run(async()=>{
const data=new FormData(form),d=Object.fromEntries(data),kind=form.dataset.form;
if(kind==="search"){S.query=d.query.trim();S.category=null;S.sale=false;S.inStock=false;S.maxPrice=null;await go("search");return;}
if(kind==="filter"){S.inStock=data.has("stock");S.sale=data.has("sale");S.maxPrice=d.max?pence(d.max):null;S.sort=d.sort;render();return;}
if(kind==="add"){S.paymentOrderId=null;S.paymentKey=null;S.checkoutKey=null;cartAdd(num(d.id),num(d.qty),nullable(d.variant_id));return;}
if(kind==="login"||kind==="register"){
if(kind==="register")await API.request("/register","POST",{name:d.name,email:d.email,password:d.password,accepted:data.has("accepted")});
S.user=await API.request("/login","POST",{email:d.email,password:d.password});await refresh();const target=S.afterLogin||(S.user.role==="admin"?"cms-dashboard":"account");S.afterLogin=null;await go(target);toast("Signed in");return;
}
if(kind==="account"){S.user=await API.request("/account","PUT",{name:d.name,address:{phone:d.phone,address:d.address,city:d.city,postcode:d.postcode}});render();toast("Account saved");return;}
if(kind==="checkout"){S.paymentOrderId=null;S.paymentKey=null;S.checkoutKey=null;S.delivery={name:d.name,phone:d.phone,address:d.address,city:d.city,postcode:d.postcode};S.method=d.method;await quote();if(!S.quote)throw Error(S.quoteError||"Basket is empty");await go("payment");return;}
if(kind==="category"){const cid=S.categoryEdit;await API.request("/admin/categories"+(cid?"/"+cid:""),cid?"PUT":"POST",{name:d.name,parent_id:nullable(d.parent_id)});S.categoryEdit=null;await refresh();render();toast("Category saved");return;}
if(kind==="order-filter"){S.orderFilter=d.status;S.orderQuery=d.query;render();return;}
if(kind==="forgot"){await API.request("/password/request","POST",{email:d.email});toast("If the account exists and delivery succeeds, a reset link will be sent.");return;}
if(kind==="reset"){await API.request("/password/reset","POST",{token:S.resetToken,password:d.password});S.resetToken=null;S.user=null;await refresh();await go("auth");toast("Password reset. Sign in with your new password.");return;}
if(kind==="cms-search"){S.cmsQuery=d.query;render();return;}
if(kind==="product"){const specs={};for(const line of d.specs.split("\n")){if(!line.trim())continue;const i=line.indexOf(":");if(i<1)throw Error("Enter specifications as Key: Value");specs[line.slice(0,i).trim()]=line.slice(i+1).trim();}const variants=[];for(const line of d.variants.split("\n")){if(!line.trim())continue;const parts=line.split("|").map(x=>x.trim());if(parts.length!==4)throw Error("Use SKU | Option | Price | Stock for each variant");variants.push({sku:parts[0],label:parts[1],price:pence(parts[2]),stock:num(parts[3])});}const payload={variants,image_ids:data.getAll("image_ids").map(Number),name:d.name,sku:d.sku,category_id:num(d.category_id),price:pence(d.price),old_price:d.old_price===""?null:pence(d.old_price),stock:num(d.stock),threshold:num(d.threshold),published:num(d.published),description:d.description,specs,image_id:nullable(d.image_id),manual_id:nullable(d.manual_id)};const result=await API.request("/admin/products"+(S.editId?"/"+S.editId:""),S.editId?"PUT":"POST",payload);S.editId=result.id;await refresh();render();toast("Product saved");return;}
if(kind==="media"){const payload=await API.file(data.get("file"));await adminSave("/media",payload);return;}
if(kind==="homepage"){const publish=event.submitter?.value==="publish";await adminSave("/config/"+(publish?"homepage":"homepage_draft"),{title:d.title,copy:d.copy,button:d.button,image:nullable(d.image)},"PUT");return;}
if(kind==="payments"){S.paymentSettings=await API.request("/admin/payments","PUT",{provider:d.provider,adapter:d.adapter,base_url:d.base_url,public_key:d.public_key,mode:d.mode,enabled:data.has("enabled"),secret_key:d.secret_key||"",webhook_secret:d.webhook_secret||""});await refresh();render();toast("Sandbox settings saved");return;}
if(kind==="settings"){await adminSave("/config/settings",{company:d.company,phone:d.phone,email:d.email,address:d.address,tax:num(d.tax),standard:pence(d.standard),express:pence(d.express)},"PUT");return;}
if(kind==="support"){await adminSave("/config/support",d,"PUT");}
});
});
document.addEventListener("change",event=>{const target=event.target;if(target.name==="variant_id"&&target.closest('[data-form="add"]')){S.variantId=Number(target.value);render();}});
document.addEventListener("input",event=>{
const target=event.target;if(!target.closest('[data-form="homepage"]'))return;
const preview=el("preview-"+target.name);
if(!preview)return;
if(target.name==="image"){preview.replaceChildren();if(target.value){const img=document.createElement("img");img.className="functional-image";img.src="/api/media/"+Number(target.value);img.alt="Homepage campaign";preview.append(img);}else preview.textContent="Homepage image / Ad";}else preview.textContent=target.value;
});
async function fromHash(){const [id,query=""]=(location.hash.slice(1)||"home").split("?");const options=Object.fromEntries(new URLSearchParams(query));if(id==="reset"&&options.token){S.resetToken=options.token;history.replaceState(null,"","#reset");}if(id==="search")S.query=options.query||"";await go(id,options,false);}
window.addEventListener("hashchange",()=>run(fromHash));
window.addEventListener("popstate",()=>run(fromHash));
window.addEventListener("resize",()=>{if(!reviewMode){const next=viewportDevice();if(next!==S.device){S.device=next;el("deviceStage").className="device-stage "+next;if(S.screen.startsWith("cms-"))render();}}});
run(async()=>{S.user=(await API.request("/session")).user;await refresh();await fromHash();});
})();
