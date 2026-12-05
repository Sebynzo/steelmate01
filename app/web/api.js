"use strict";
window.SteelmateAPI = {
 async request(path, method = "GET", data = {}, extraHeaders = {}) {
   const options = {method, credentials:"same-origin", headers:{"Accept":"application/json",...extraHeaders}};
   if(method !== "GET"){ options.headers["Content-Type"]="application/json";options.headers["X-Steelmate"]="1";options.body=JSON.stringify(data); }
   const response=await fetch("/api"+path,options);
   const result=await response.json();
   if(!response.ok) throw new Error(result.error || "Request failed");
   return result;
 },
 async file(file) {
   if(!file || file.size>5*1024*1024) throw new Error("Choose a file under 5 MiB");
   return new Promise((resolve,reject)=>{
     const reader=new FileReader();
     reader.onload=()=>resolve({name:file.name,data:String(reader.result).split(",")[1]});
     reader.onerror=()=>reject(new Error("Unable to read file"));
     reader.readAsDataURL(file);
   });
 }
};
