const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const ctx={window:{},Intl};vm.createContext(ctx);
vm.runInContext(fs.readFileSync("app/web/views.js","utf8"),ctx);
const p={id:1,name:"<script>test</script>",sku:"TEST",price:12345,old_price:15000,stock:3,threshold:1,published:1,category_id:1,description:"Test",specs:{Resolution:"4K"},image_id:null,manual_id:null};
const cat={products:[p],categories:[{id:1,name:"Cameras",parent_id:null}],settings:{company:"Steelmate",tax:20,standard:499,express:899},homepage:{title:"Title",copy:"Copy",button:"Browse",image:null},navigation:[1],support:{},media:[],homepage_draft:{title:"Title",copy:"Copy",button:"Browse",image:null}};
const S={catalog:cat,admin:cat,cart:[{id:1,qty:2}],user:{id:1,name:"User",role:"admin",email:"user@example.test",address:{}},quote:{items:[{id:1,name:p.name,qty:2,total:24690}],subtotal:24690,shipping:499,total:25189},orders:[],adminOrders:[],delivery:{name:"User"},method:"standard",selected:1,editId:1,query:"",cmsQuery:"",screen:"home",sort:"name"};
const V=ctx.window.SteelmateViews(S);
const ids=["home","categories","listing","search","product","cart","checkout","payment","auth","account","orders","tracking","cms-dashboard","cms-orders","cms-editor","cms-products","cms-product-edit","cms-media","cms-navigation","cms-settings"];
for(const id of ids){S.screen=id;const html=V[id]();assert.ok(html.length>200,id);assert.ok(!html.includes("<script>test</script>"),id);}
assert.match(V["cms-products"](),/name="name"/);
assert.match(V["cms-products"](),/name="parent_id"/);
assert.doesNotMatch(V["cms-products"](),/Category description|Category image/);
assert.match(V.payment(),/Payment integration pending/);
assert.match(V.cart(),/251\.89/);
console.log("20 view render and escaping checks passed");
