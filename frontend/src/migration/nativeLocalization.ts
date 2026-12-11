import type { i18n } from 'i18next';

// Translate explicit build-time annotations only; do not touch user names,
// credentials, URLs, input values or configuration JSON.
export function localizeNative(i18n:i18n, root:ParentNode=document):()=>void {
 const translate=(key:string|null)=>key&&i18n.exists(key)?String(i18n.t(key)):null;
 const attributes=['placeholder','aria-label','title'] as const;
 const seen=new WeakSet<Element>();
 function apply(){
   if(i18n.language==='ru-RU')return;
   root.querySelectorAll<HTMLElement>('[data-wpo-msg],[data-wpo-placeholder],[data-wpo-aria-label],[data-wpo-title]').forEach(node=>{
     if(seen.has(node)||node.closest('textarea,script,style,[contenteditable=true]'))return;
     seen.add(node);
     if(!node.children.length){
       const text=translate(node.dataset.wpoMsg||null);
       if(text!==null&&node.textContent!==text)node.textContent=text;
     }
     for(const name of attributes){
       const text=translate(node.getAttribute('data-wpo-'+name));
       if(text!==null&&node.getAttribute(name)!==text)node.setAttribute(name,text);
     }
   });
   if(root===document){
    const titles:Record<string,string>={dashboard:'menu.dashboard',connections:'menu.inbounds',users:'menu.clients',monitoring:'engine.monitoring',cascade:'engine.cascade',nodes:'menu.nodes',routing:'menu.routing',updates:'engine.updates',settings:'pages.settings.title'};
    const text=translate(titles[document.body.dataset.page||'']||null);
    if(text)document.title=text+' · WPO';
   }
 }
 apply();
 const observer=new MutationObserver(records=>{
  if(records.some(r=>Array.from(r.addedNodes).some(n=>n.nodeType===Node.ELEMENT_NODE)))apply();
 });
 observer.observe(root===document?document.body:root,{childList:true,subtree:true});
 return ()=>observer.disconnect();
}
