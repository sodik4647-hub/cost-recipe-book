"use strict";

const $ = id => document.getElementById(id);
const unitLabels = {g:"г",kg:"кг",ml:"мл",l:"л",pc:"шт",serving:"порц."};
const dimensions = {mass:"Масса",volume:"Объём",count:"Поштучно"};
const families = {mass:["g","kg"],volume:["ml","l"],count:["pc"]};
const workspace = {state:null, reload:0, serial:0, draft:null, report:null, queryEpoch:0, queryRequest:null, fetchingReport:false, history:{epoch:0, request:null, prepared:null, pending:false}, scenario:{epoch:0, request:null, visible:false, pending:false}, prep:{epoch:0, request:null, prepared:null, pending:false}, priceImport:{epoch:0, request:null, prepared:null, pending:false, writing:false, loadingFile:false, edited:false}};
const collator = new Intl.Collator("ru",{numeric:true,sensitivity:"base"});
const maxName = 120;

function element(tag, value="", className="") {
  const box = document.createElement(tag);
  if (className) box.className=className;
  if (value) box.textContent=value;
  return box;
}

function status(id, value="", phase="") {
  const box=$(id); if (!box) return;
  box.textContent=value;
  if (phase) box.dataset.state=phase; else delete box.dataset.state;
}

function exactDate(value) {
  if (!/^20\d{2}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value+"T00:00:00.000Z");
  return Number.isFinite(parsed.valueOf()) && parsed.toISOString().slice(0,10)===value;
}
function today() {
  const now=new Date();
  return [now.getFullYear(),now.getMonth()+1,now.getDate()].map((v,i)=>String(v).padStart(i?2:4,"0")).join("-");
}
const unitLabel = unit => unitLabels[unit] || unit;
function inYieldFamily(unit) {
  return families.mass.includes(unit) ? families.mass :
    families.volume.includes(unit) ? families.volume : unit ? [unit] : [];
}

function parseDecimal(raw, scale, limit, allowZero=false) {
  const text=raw.trim().replace(",",".");
  if (!(new RegExp(`^\\d{1,16}(?:\\.\\d{1,${scale}})?$`)).test(text)) return null;
  let [whole,fraction=""]=text.split(".");
  whole=String(BigInt(whole));
  const minor=BigInt(whole)*10n**BigInt(scale)+BigInt(fraction.padEnd(scale,"0")||"0");
  if (minor>BigInt(limit)*10n**BigInt(scale) || (!allowZero && minor===0n)) return null;
  fraction=fraction.replace(/0+$/,"");
  return whole+(fraction?"."+fraction:"");
}

function decimalText(value) {
  const [whole,fraction]=String(value).split(".");
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g,"\u202f")+(fraction!==undefined?","+fraction:"");
}
function money(value,currency) { return value===null||value===undefined?"Нет цены":`${decimalText(value)} ${currency}`; }
function amount(quantity, unit) {return `${decimalText(quantity)} ${unitLabel(unit)}`;}
const byName=(a,b)=>collator.compare(a.name,b.name)||a.id.localeCompare(b.id);
const recipe=id=>workspace.state?.recipes.find(row=>row.id===id);
const ingredient=id=>workspace.state?.ingredients.find(row=>row.id===id);

function option(value, label) { const opt=element("option", label); opt.value=value; return opt; }
function replaceChoices(select, entries, value, placeholder=null) {
  if (!select) return;
  const opts=entries.map(([key,label])=>option(key,label));
  if (placeholder!==null) opts.unshift(option("",placeholder));
  select.replaceChildren(...opts);
  if (opts.some(opt=>opt.value===value)) select.value=value;
  else if (placeholder!==null) select.value="";
}
function unitChoices(select, list, selected=select?.value) {
  replaceChoices(select,list.map(unit=>[unit,unitLabel(unit)]),selected);
}

async function request(path, options={}) {
  const headers={Accept:options.raw ? "text/csv" : "application/json"};
  if (options.body!==undefined) headers["Content-Type"]="application/json";
  let res;
  try {
    res=await fetch(path,{method:options.method||"GET",credentials:"same-origin",cache:"no-store",
      headers,body:options.body===undefined?undefined:JSON.stringify(options.body),signal:options.signal});
  } catch (error) {
    if (error.name==="AbortError") throw error;
    const failure=new Error("Связь с локальной книгой прервалась."); failure.network=true; throw failure;
  }
  if (!res.ok) {
    const data=await res.json().catch(()=>({}));
    const failure=new Error(data.message||(typeof data.error==="string"?data.error:"Сервер не смог выполнить запрос."));
    failure.code=data.code||data.error||""; failure.status=res.status; throw failure;
  }
  return options.raw?res.blob():res.json();
}

function activeNode(node) { return node && node.isConnected && !node.disabled && !node.closest("[hidden]"); }

function renderCollections() {
  const state=workspace.state; if (!state) return;
  $("workspace-currency").textContent=state.currency;
  const ingredients=[...state.ingredients].sort(byName);
  const recipes=[...state.recipes].sort(byName);
  const ingNodes=ingredients.map(row=>{
    const item=element("li","","ingredient-row");
    const description=element("div","","ingredient-info");
    description.append(element("strong",row.name,"ingredient-name"),element("p",
      `${dimensions[row.dimension]} · ${row.prices.length?"Записей цены: "+row.prices.length:"Без цены"}`,"ingredient-meta"));
    const actions=element("div","","ingredient-actions");
    const edit=element("button","Изменить","ingredient-edit"); edit.type="button"; edit.dataset.id=row.id;
    edit.setAttribute("aria-label",`Изменить ингредиент ${row.name}`);
    const prices=element("button","Цены","ingredient-add-price"); prices.type="button"; prices.dataset.id=row.id;
    prices.setAttribute("aria-label",`Цены: ${row.name}`);
    actions.append(edit,prices); item.append(description,actions); return item;
  });
  const recipeNodes=recipes.map(row=>{
    const item=element("li","","recipe-row");
    const description=element("div","","recipe-info");
    description.append(element("strong",row.name,"recipe-name"),element("p",
      `Выход: ${amount(row.yieldQuantity,row.yieldUnit)} · Строк: ${row.items.length}`,"recipe-meta"));
    const actions=element("div","","recipe-actions");
    const edit=element("button","Изменить","recipe-edit"); edit.type="button"; edit.dataset.id=row.id;
    edit.setAttribute("aria-label",`Изменить рецепт ${row.name}`);
    const quote=element("button","К расчёту","recipe-quote"); quote.type="button"; quote.dataset.id=row.id;
    quote.setAttribute("aria-label",`К расчёту: ${row.name}`);
    actions.append(edit,quote); item.append(description,actions); return item;
  });
  $("ingredients-list").replaceChildren(...ingNodes); $("ingredient-empty").hidden=!!ingNodes.length;
  $("recipes-list").replaceChildren(...recipeNodes); $("recipe-empty").hidden=!!recipeNodes.length;
  replaceChoices($("quote-recipe"),recipes.map(row=>[row.id,row.name]),$("quote-recipe").value,"Выберите рецепт");
  $("ingredient-open").disabled=false;
  $("recipe-open").disabled=!(ingredients.length||recipes.length);
  if ($("settings-open")) $("settings-open").disabled=state.ingredients.some(row=>row.prices.length);
  syncQuote();
  syncHistory({refreshOptions:true});
  syncScenario({refreshOptions:true});
  renderPrepOptions({catalogueChanged:true});
  renderImportCatalogue();
}

function editorEntity(draft) {
  if (!draft?.id) return null;
  return draft.kind==="recipe"?recipe(draft.id):ingredient(draft.id);
}
function editFingerprint(kind, obj) {
  if (!obj || !["ingredient","recipe"].includes(kind)) return "";
  return kind==="ingredient"?JSON.stringify([obj.name,obj.dimension]):JSON.stringify([obj.name,obj.yieldQuantity,obj.yieldUnit,
    obj.items.map(line=>[line.kind,line.refId,line.quantity,line.unit,line.lossPct])]);
}
function conflictDetails(out,current,kind) {
  if (!out) return;
  out.replaceChildren();
  if (!current) return;
  out.append(element("strong","Последняя сохранённая версия"),element("p",current.name));
  if (kind==="ingredient") out.append(element("p",dimensions[current.dimension]));
  if (kind==="recipe") {
    out.append(element("p",`Выход: ${amount(current.yieldQuantity,current.yieldUnit)}`));
    const list=element("ol");
    current.items.forEach(line=>{
      const row=(line.kind==="ingredient"?ingredient:recipe)(line.refId);
      list.append(element("li",`${row?.name||"Недоступная строка"}: ${amount(line.quantity,line.unit)}, потери ${decimalText(line.lossPct)}%`));
    });
    out.append(list);
  }
}
function inspectDraftAfterRefresh(draft) {
  if (!draft || workspace.draft!==draft || !workspace.state) return;
  if (draft.kind==="price") renderPriceHistory(ingredient(draft.id));
  if (draft.kind==="ingredient"||draft.kind==="recipe") {
    const entity=editorEntity(draft);
    draft.conflict=Boolean(draft.id && editFingerprint(draft.kind,entity)!==draft.base);
    const panel=$(`${draft.kind}-conflict`), button=$(`${draft.kind}-rebase`);
    if (panel) { panel.hidden=!draft.conflict; if (draft.conflict) conflictDetails(panel,entity,draft.kind); }
    if (button) button.hidden=!draft.conflict;
    if (draft.kind==="recipe") refreshRecipeChoices();
  }
  setEditorBusy(draft,false);
}
function absorb(state,notice="") {
  if (!state || !Array.isArray(state.recipes) || !Array.isArray(state.ingredients) || !Number.isSafeInteger(state.revision)) return false;
  if (workspace.state && state.revision<workspace.state.revision) return false;
  const previous=workspace.state?.revision; workspace.state=state;
  if (previous!==undefined && previous!==state.revision && (workspace.report||workspace.fetchingReport)) invalidateReport("Данные книги обновились. Рассчитайте стоимость снова.");
  if (previous!==undefined && previous!==state.revision && (workspace.history.prepared||workspace.history.pending)) {
    clearHistory("Книга обновилась. Сравните цены заново.");
  }
  if (previous!==undefined && previous!==state.revision && (workspace.scenario.visible||workspace.scenario.pending)) {
    clearScenario("Книга обновилась. Проверьте условный расчёт заново.");
  }
  if (previous!==undefined && previous!==state.revision && (workspace.prep.prepared||workspace.prep.pending)) {
    clearPrep("Книга обновилась. Пересчитайте сводку.");
  }
  if (previous!==undefined && previous!==state.revision && (workspace.priceImport.prepared||workspace.priceImport.pending) && !workspace.priceImport.writing) {
    clearPriceImport("Книга обновилась. Проверьте этот файл ещё раз.",true);
  }
  renderCollections();
  if (notice) status("status-bar",notice,"success");
  return true;
}
async function reloadWorkspace() {
  const epoch=++workspace.reload;
  $("reload-state").disabled=true;
  status("status-bar","Читаем локальную книгу…","busy");
  try {
    const state=await request("/api/state");
    if (epoch!==workspace.reload) return;
    if (absorb(state,"Данные открыты. Изменения хранятся локально.")) inspectDraftAfterRefresh(workspace.draft);
  } catch(error) {
    if (epoch===workspace.reload) status("status-bar",error.message+" Нажмите «Обновить книгу».","error");
  } finally { if (epoch===workspace.reload) { $("reload-state").hidden=false; $("reload-state").disabled=false; } }
}

function openEditor(kind,id,opener) {
  const dialog=$(`${kind}-dialog`);
  if (!dialog || dialog.open || workspace.draft || !workspace.state) return null;
  const draft={kind,id,opener,serial:++workspace.serial,busy:false,conflict:false,uncertain:null};
  draft.base=editFingerprint(kind,editorEntity(draft));
  workspace.draft=draft;
  status(`${kind}-feedback`);
  if ($(`${kind}-rebase`)) $(`${kind}-rebase`).hidden=true;
  if ($(`${kind}-conflict`)) $(`${kind}-conflict`).hidden=true;
  return draft;
}
function focusBack(draft) {
  if (activeNode(draft.opener)) { draft.opener.focus(); return; }
  let match=null;
  if (draft.id) {
    const cls=draft.kind==="price"?".ingredient-add-price":draft.kind==="ingredient"?".ingredient-edit":".recipe-edit";
    if (/^[a-f0-9]{32}$/.test(draft.id)) match=document.querySelector(`${cls}[data-id="${draft.id}"]`);
  }
  const fallback=match||$(`${draft.kind==="price"?"ingredient":draft.kind}-open`)||$("reload-state");
  if (activeNode(fallback)) fallback.focus();
}
function closeEditor(kind) {
  const draft=workspace.draft;
  if (!draft || draft.kind!==kind || draft.busy) return;
  workspace.draft=null;
  if ($(`${kind}-dialog`).open) $(`${kind}-dialog`).close();
  focusBack(draft);
}
function setEditorBusy(draft,busy) {
  if (workspace.draft!==draft) return;
  const dialog=$(`${draft.kind}-dialog`);
  if (busy && !draft.busy) {
    draft.controls=new Map();
    dialog.querySelectorAll("input,select,textarea,button").forEach(control=>{
      draft.controls.set(control,control.disabled); control.disabled=true;
    });
  }
  if (!busy && draft.controls) {
    for (const [control,disabled] of draft.controls) if (control.isConnected) control.disabled=disabled;
    draft.controls=null;
  }
  draft.busy=busy;
  $(`${draft.kind}-save`).disabled=busy||draft.conflict||!!draft.uncertain;
  dialog.setAttribute("aria-busy",String(busy));
}
function clarifyRebase(kind) {
  const draft=workspace.draft;
  if (!draft || draft.kind!==kind || draft.busy || !draft.conflict) return;
  draft.base=editFingerprint(kind,editorEntity(draft));
  draft.conflict=false;
  $(`${kind}-rebase`).hidden=true; $(`${kind}-conflict`).hidden=true;
  setEditorBusy(draft,false);
  status(`${kind}-feedback`,"Ваш черновик не изменился. Если всё верно, сохраните его отдельным действием.","success");
  $(`${kind}-save`).focus();
}

function canonicalIDSet(kind) {
  const group=kind==="ingredient"?workspace.state.ingredients:workspace.state.recipes;
  return new Set(group.map(row=>row.id));
}
function createdMatches(kind,saved,values) {
  if (saved.name!==values.name) return false;
  if (kind==="ingredient") return saved.dimension===values.dimension;
  if (saved.yieldQuantity!==values.yieldQuantity||saved.yieldUnit!==values.yieldUnit||saved.items.length!==values.items.length) return false;
  return editFingerprint("recipe",saved)===editFingerprint("recipe",values);
}
function createUncertainty(plan,draft,initialIDs) {
  if (draft.id || !["ingredient","recipe"].includes(draft.kind)) return null;
  return {values:plan.body,ids:initialIDs};
}
async function commit(draft, plan) {
  if (!draft || draft!==workspace.draft || draft.busy || draft.conflict) return;
  const channel=`${draft.kind}-feedback`, rev=workspace.state.revision;
  const originalIDs=!draft.id&&["ingredient","recipe"].includes(draft.kind)?canonicalIDSet(draft.kind):null;
  if (draft.uncertain) {
    status(channel,"Сначала обновите данные книги: предыдущая запись могла уже сохраниться. Ваш черновик на месте.","error");
    return;
  }
  setEditorBusy(draft,true); status(channel,"Сохраняем локально…","busy");
  try {
    const state=await request(plan.path,{method:plan.method,body:{revision:rev,...plan.body}});
    if (workspace.draft!==draft) return;
    absorb(state,plan.success); setEditorBusy(draft,false); closeEditor(draft.kind);
  } catch(error) {
    if (workspace.draft!==draft) return;
    if (error.network) {
      draft.uncertain=createUncertainty(plan,draft,originalIDs);
      if (draft.uncertain && $(`${draft.kind}-rebase`)) {
        const rebase=$(`${draft.kind}-rebase`); rebase.hidden=false; rebase.textContent="Проверить, сохранилась ли запись";
      }
      status(channel,error.message+(draft.uncertain?" Запись могла сохраниться; проверьте состояние книги перед повтором.":" Черновик сохранён в форме; проверьте данные перед повтором."),"error");
    } else if (error.status===409&&error.code==="stale") {
      try {
        const updated=await request("/api/state");
        if (workspace.draft!==draft) return;
        absorb(updated); setEditorBusy(draft,false); inspectDraftAfterRefresh(draft);
        status(channel,draft.conflict?"Эта запись изменилась в другой вкладке. Сверьте сохранённую версию; ваш черновик остался в форме.":
          "В книге есть более свежие изменения. Черновик сохранён в форме. Проверьте поля и нажмите «Сохранить» ещё раз.","error");
      } catch(_) {
        if (workspace.draft===draft) status(channel,"Не удалось обновить книгу. Ваш черновик остался в форме.","error");
      }
    } else status(channel,error.message,"error");
  } finally { if (workspace.draft===draft) setEditorBusy(draft,false); }
}
async function reconcileUncertain(draft) {
  if (!draft || draft!==workspace.draft || !draft.uncertain || draft.busy) return;
  const former=draft.uncertain, channel=`${draft.kind}-feedback`;
  setEditorBusy(draft,true);
  try {
    const state=await request("/api/state");
    if (workspace.draft!==draft) return;
    absorb(state); setEditorBusy(draft,false); inspectDraftAfterRefresh(draft);
    const group=draft.kind==="ingredient"?state.ingredients:state.recipes;
    const matches=group.filter(row=>!former.ids.has(row.id)&&createdMatches(draft.kind,row,former.values));
    draft.uncertain=null;
    if (matches.length) {
      status(channel,matches.length===1?"Похожая запись появилась в книге: предыдущая попытка могла пройти. Сверьте её, прежде чем создавать ещё одну.":
        "Появилось несколько совпадающих записей. Сверьте их, прежде чем создавать ещё одну.","error");
      draft.uncertain=former;
      if ($(`${draft.kind}-rebase`)) $(`${draft.kind}-rebase`).hidden=false;
    } else {
      if ($(`${draft.kind}-rebase`)) $(`${draft.kind}-rebase`).hidden=true;
      status(channel,"Новая совпадающая запись не появилась. Проверьте поля и при необходимости сохраните снова.","success");
    }
  } catch(error) {if (workspace.draft===draft) status(channel,error.message,"error");}
  finally {if (workspace.draft===draft) setEditorBusy(draft,false);}
}

function readName(control) {
  const name=control.value.trim().normalize("NFC");
  return name&&Array.from(name).length<=maxName?name:null;
}
function complain(kind,message,field) {
  status(`${kind}-feedback`,message,"error");
  if (field && !field.disabled) field.focus();
}

function showIngredient(id,opener) {
  const row=ingredient(id), draft=openEditor("ingredient",id,opener);
  if (!draft) return;
  $("ingredient-heading").textContent=row?"Изменить ингредиент":"Новый ингредиент";
  $("ingredient-name").value=row?.name||"";
  $("ingredient-dimension").value=row?.dimension||"mass";
  $("ingredient-dimension").disabled=!!row;
  const rebase=$("ingredient-rebase");
  if (rebase) rebase.textContent="Сверил, продолжить с моим черновиком";
  setEditorBusy(draft,false);
  $("ingredient-dialog").showModal(); $("ingredient-name").focus();
}
function renderPriceHistory(row) {
  if (!row) return;
  const currency=workspace.state.currency;
  $("price-heading").textContent=`Цены: ${row.name}`;
  if ($("price-context")) $("price-context").textContent=`${dimensions[row.dimension]} · ${currency}`;
  const history=[...row.prices].sort((a,b)=>a.effectiveDate<b.effectiveDate?1:-1);
  $("price-history").replaceChildren(...history.map(price=>{
    const item=element("li","","price-history-row");
    const date=element("time",price.effectiveDate); date.dateTime=price.effectiveDate;
    item.append(date,element("span",amount(price.packQuantity,price.packUnit)),element("strong",money(price.amount,currency)));
    return item;
  }));
  if (!history.length) $("price-history").append(element("li","Для этого ингредиента ещё нет цен.","price-history-row"));
}
function echoDate(fieldId,noteId) {
  const input=$(fieldId),note=$(noteId);
  if (input&&note) note.textContent=exactDate(input.value)?`Дата в книге: ${input.value}`:"";
}
function showPrices(id,opener) {
  const row=ingredient(id), draft=row&&openEditor("price",id,opener);
  if (!draft) return;
  $("price-date").value=""; $("price-amount").value=""; $("price-pack-quantity").value="";
  unitChoices($("price-pack-unit"),families[row.dimension],families[row.dimension][0]);
  echoDate("price-date","price-date-note"); renderPriceHistory(row);
  setEditorBusy(draft,false);
  $("price-dialog").showModal(); $("price-date").focus();
}

function recipeLineValues(line) {
  return {
    kind:line.querySelector(".recipe-line-kind").value,
    refId:line.querySelector(".recipe-line-reference").value,
    quantity:line.querySelector(".recipe-line-quantity").value,
    unit:line.querySelector(".recipe-line-unit").value,
    lossPct:line.querySelector(".recipe-line-loss").value
  };
}
function adaptRecipeLine(line, previous=recipeLineValues(line)) {
  const refs=line.querySelector(".recipe-line-reference");
  const unit=line.querySelector(".recipe-line-unit");
  const kind=line.querySelector(".recipe-line-kind").value;
  const known=kind==="ingredient"?workspace.state.ingredients:workspace.state.recipes.filter(row=>row.id!==workspace.draft?.id);
  const old=previous.refId;
  replaceChoices(refs,[...known].sort(byName).map(row=>[row.id,row.name]),old,"Выберите из списка");
  const row=(kind==="ingredient"?ingredient:recipe)(refs.value);
  const choices=row?(kind==="ingredient"?families[row.dimension]:inYieldFamily(row.yieldUnit)):[];
  unitChoices(unit,choices,previous.unit);
  const lostDimension=!!previous.unit && !!row && old===refs.value && !choices.includes(previous.unit);
  if (lostDimension) {
    unit.prepend(option("","Единица изменилась"));
    unit.value="";
    line.dataset.unitChanged="true";
  } else delete line.dataset.unitChanged;
  refs.disabled=!known.length; unit.disabled=!choices.length;
}
let lineCounter=0;
function lineField(caption,control) {
  const label=element("label","","field");
  label.htmlFor=control.id;
  label.append(element("span",caption),control);
  return label;
}
function lineNumber(className,id,value) {
  const input=element("input","",className);
  input.type="text"; input.inputMode="decimal"; input.id=id;
  input.maxLength=12; input.autocomplete="off"; input.value=value;
  return input;
}
function newRecipeLine(values={kind:"ingredient",refId:"",quantity:"",unit:"",lossPct:"0"}) {
  const id=++lineCounter;
  const block=element("fieldset","","recipe-line");
  block.append(element("legend","Строка","recipe-line-legend"));
  const type=element("select","","recipe-line-kind"); type.id=`line-kind-${id}`;
  type.append(option("ingredient","Ингредиент"),option("recipe","Подрецепт"));
  type.value=values.kind;
  const ref=element("select","","recipe-line-reference"); ref.id=`line-reference-${id}`;
  const qty=lineNumber("recipe-line-quantity",`line-quantity-${id}`,values.quantity); qty.required=true;
  const unit=element("select","","recipe-line-unit"); unit.id=`line-unit-${id}`;
  const loss=lineNumber("recipe-line-loss",`line-loss-${id}`,values.lossPct);
  const remove=element("button","Убрать строку","recipe-line-remove action"); remove.type="button";
  block.append(lineField("Вид строки",type),lineField("Из книги",ref),lineField("Количество нетто",qty),
    lineField("Единица",unit),lineField("Потери, %",loss),remove);
  type.addEventListener("change",()=>adaptRecipeLine(block,{refId:"",unit:""}));
  ref.addEventListener("change",()=>adaptRecipeLine(block,{refId:ref.value,unit:""}));
  remove.addEventListener("click",()=>{
    if (workspace.draft?.busy) return;
    const neighboring=(block.nextElementSibling||block.previousElementSibling)?.querySelector(".recipe-line-kind");
    block.remove(); refreshRecipeLines();
    (neighboring||$("recipe-add-line")).focus();
  });
  adaptRecipeLine(block,values);
  return block;
}
function refreshRecipeLines() {
  const lines=[...$("recipe-items").children];
  lines.forEach((line,i)=>{
    line.querySelector("legend").textContent=`Строка ${i+1}`;
    line.querySelector(".recipe-line-remove").setAttribute("aria-label",`Убрать строку ${i+1}`);
  });
  $("recipe-add-line").disabled=lines.length>=20;
}
function refreshRecipeChoices() { $("recipe-items").querySelectorAll(".recipe-line").forEach(line=>adaptRecipeLine(line)); }
function appendRecipeLine(focus=false,values) {
  if ($("recipe-items").children.length>=20) return;
  const row=newRecipeLine(values); $("recipe-items").append(row); refreshRecipeLines();
  if (focus) row.querySelector(".recipe-line-kind").focus();
}
function showRecipe(id,opener) {
  const row=recipe(id), draft=openEditor("recipe",id,opener);
  if (!draft) return;
  $("recipe-heading").textContent=row?"Изменить рецепт":"Новый рецепт";
  $("recipe-name").value=row?.name||"";
  $("recipe-yield-quantity").value=row?.yieldQuantity||"";
  $("recipe-yield-unit").value=row?.yieldUnit||"serving";
  $("recipe-items").replaceChildren();
  if (row) row.items.forEach(values=>appendRecipeLine(false,values)); else appendRecipeLine();
  const rebase=$("recipe-rebase");
  if (rebase) rebase.textContent="Сверил, продолжить с моим черновиком";
  setEditorBusy(draft,false);
  $("recipe-dialog").showModal(); $("recipe-name").focus();
}
function showSettings(opener) {
  const draft=openEditor("settings",null,opener); if (!draft) return;
  $("settings-currency").value=workspace.state.currency;
  setEditorBusy(draft,false);
  $("settings-dialog").showModal(); $("settings-currency").focus();
}

function submitIngredient() {
  const draft=workspace.draft;
  if (draft?.kind!=="ingredient") return;
  const name=readName($("ingredient-name"));
  if (!name) return complain("ingredient","Введите название до 120 символов.",$("ingredient-name"));
  const body=draft.id?{id:draft.id,name}:{name,dimension:$("ingredient-dimension").value};
  return commit(draft,{path:"/api/ingredients",method:draft.id?"PATCH":"POST",body,success:"Ингредиент сохранён."});
}
function submitPrice() {
  const draft=workspace.draft;
  if (draft?.kind!=="price") return;
  const effectiveDate=$("price-date").value,packUnit=$("price-pack-unit").value;
  const packQuantity=parseDecimal($("price-pack-quantity").value,3,1000000);
  const price=parseDecimal($("price-amount").value,2,10000000,true);
  if (!exactDate(effectiveDate)) return complain("price","Выберите дату с 2000 по 2099 год.",$("price-date"));
  if (packQuantity===null) return complain("price","Размер упаковки: число больше нуля, до миллиона и до трёх знаков после запятой.",$("price-pack-quantity"));
  if (price===null) return complain("price","Цена: число от 0 до 10 000 000, до двух знаков после запятой.",$("price-amount"));
  const body={ingredientId:draft.id,effectiveDate,packQuantity,packUnit,amount:price};
  return commit(draft,{path:"/api/prices",method:"POST",body,success:"Запись цены сохранена. Другие даты не изменены."});
}
function submitRecipe() {
  const draft=workspace.draft;
  if (draft?.kind!=="recipe") return;
  const name=readName($("recipe-name")), yieldUnit=$("recipe-yield-unit").value;
  const yieldQuantity=parseDecimal($("recipe-yield-quantity").value,3,1000000);
  if (!name) return complain("recipe","Введите название до 120 символов.",$("recipe-name"));
  if (yieldQuantity===null) return complain("recipe","Выход партии: число больше нуля, до миллиона и до трёх знаков после запятой.",$("recipe-yield-quantity"));
  const rows=[...$("recipe-items").children],items=[];
  if (!rows.length) return complain("recipe","Добавьте хотя бы одну строку состава.",$("recipe-add-line"));
  for (const [index,row] of rows.entries()) {
    const {kind,refId,quantity,unit,lossPct}=recipeLineValues(row);
    const qty=parseDecimal(quantity,3,1000000),loss=parseDecimal(lossPct===""?"0":lossPct,2,100,true);
    const num=index+1;
    if (!refId) return complain("recipe",`Строка ${num}: выберите сохранённый ингредиент или подрецепт.`,row.querySelector(".recipe-line-reference"));
    if (!unit) return complain("recipe",`Строка ${num}: выберите совместимую единицу ещё раз.`,row.querySelector(".recipe-line-unit"));
    if (qty===null) return complain("recipe",`Строка ${num}: количество должно быть больше нуля, до миллиона и до трёх знаков после запятой.`,row.querySelector(".recipe-line-quantity"));
    if (loss===null||loss==="100") return complain("recipe",`Строка ${num}: потери от 0 до 99,99%.`,row.querySelector(".recipe-line-loss"));
    items.push({kind,refId,quantity:qty,unit,lossPct:loss});
  }
  const body={name,yieldQuantity,yieldUnit,items}; if (draft.id) body.id=draft.id;
  return commit(draft,{path:"/api/recipes",method:draft.id?"PATCH":"POST",body,success:"Рецепт сохранён."});
}
function submitSettings() {
  const draft=workspace.draft;
  if (draft?.kind!=="settings") return;
  return commit(draft,{path:"/api/settings",method:"PATCH",body:{currency:$("settings-currency").value},success:"Валюта книги сохранена."});
}

function syncQuote({resetUnit=false}={}) {
  const selected=recipe($("quote-recipe").value), family=inYieldFamily(selected?.yieldUnit);
  for (const id of ["quote-unit","quote-compare-unit"]) {
    const field=$(id), value=field.value;
    replaceChoices(field,family.map(unit=>[unit,unitLabel(unit)]),
      !resetUnit&&family.includes(value)?value:selected?.yieldUnit,family.length?null:"Выберите рецепт");
    field.disabled=!family.length;
  }
  $("quote-recipe").disabled=!workspace.state?.recipes.length;
  $("quote-compare-fields").hidden=!$("quote-compare").checked;
  $("quote-compare-quantity").disabled=!$("quote-compare").checked;
  $("quote-compare-quantity").required=$("quote-compare").checked;
  $("quote-compare-unit").disabled=!family.length||!$("quote-compare").checked;
  $("quote-preview").disabled=!selected||workspace.fetchingReport;
  $("quote-export").disabled=!workspace.report||workspace.fetchingReport;
}

function invalidateReport(message="") {
  ++workspace.queryEpoch;
  workspace.queryRequest?.abort(); workspace.queryRequest=null;
  workspace.fetchingReport=false; workspace.report=null;
  $("quote-result").hidden=true;
  $("quote-breakdown").replaceChildren();
  $("quote-comparison").replaceChildren(); $("quote-comparison").hidden=true;
  $("quote-totals").replaceChildren();
  status("quote-feedback",message,message?"warning":"");
  syncQuote();
}

function calcScope() {
  const recipeId=$("quote-recipe").value;
  const date=$("quote-date").value;
  if (!recipe(recipeId)) { complain("quote","Выберите сохранённый рецепт.",$("quote-recipe")); return; }
  if (!exactDate(date)) { complain("quote","Укажите действительную дату с 2000 по 2099 год.",$("quote-date")); return; }
  const quantity=parseDecimal($("quote-quantity").value,3,1000000), unit=$("quote-unit").value;
  if (quantity===null) {complain("quote","Укажите количество больше 0 и до миллиона, до трёх знаков после запятой.",$("quote-quantity")); return;}
  if (!unit) {complain("quote","Выберите единицу выхода.",$("quote-unit"));return;}
  const scope={recipeId,date,quantity,unit};
  if ($("quote-compare").checked) {
    const q=parseDecimal($("quote-compare-quantity").value,3,1000000), u=$("quote-compare-unit").value;
    if (q===null) {complain("quote","Введите положительное сравниваемое количество с точностью до трёх знаков.",$("quote-compare-quantity"));return;}
    if (!u) {complain("quote","Выберите единицу для сравнения.",$("quote-compare-unit"));return;}
    scope.compare={quantity:q,unit:u};
  }
  return scope;
}
function metric(name,value) {
  const range=element("div");
  range.append(element("dt",name),element("dd",value));return range;
}
function buildCostLine(line,currency) {
  const entry=element("li","","quote-line");
  entry.dataset.kind=line.kind;
  const lead=element("div","","quote-line-head");
  lead.append(element("strong",line.name),element("strong",money(line.targetCost,currency),"quote-line-amount"));
  entry.append(lead);
  entry.append(element("p",`${line.kind==="recipe"?"Подрецепт":"Ингредиент"} · Нетто на партию: ${amount(line.quantity,line.unit)} · Брутто: ${line.grossApproximate?"≈ ":""}${amount(line.grossQuantity,line.unit)} · Потери: ${decimalText(line.lossPct)}%`,"quote-children"));
  if (line.price) {
    const p=element("p","","quote-price"),date=element("time",line.price.effectiveDate);
    date.dateTime=line.price.effectiveDate;
    p.append("Упаковка: ",amount(line.price.packQuantity,line.price.packUnit)," за ",money(line.price.amount,currency),", цена с ",date);
    entry.append(p);
  } else if (line.kind==="recipe" && line.batchCost!==null) {
    entry.append(element("p","Стоимость взята из сохранённого состава подрецепта на ту же дату.","quote-price"));
  }
  if (line.missingIngredients.length) entry.append(element("p",`Нет цены на эту дату: ${line.missingIngredients.map(item=>item.name).join("; ")}.`,"quote-missing"));
  return entry;
}
function renderQuote(data) {
  const {quote,comparison}=data,currency=quote.currency;
  const title=$("quote-result-title");
  title.textContent=`${quote.recipeName}: ${amount(quote.targetQuantity,quote.targetUnit)}`;
  $("quote-totals").replaceChildren(
    metric("На нужное количество",money(quote.targetCost,currency)),
    metric(`На партию · ${amount(quote.yieldQuantity,quote.yieldUnit)}`,money(quote.batchCost,currency)),
    metric(`За 1 ${unitLabel(quote.yieldUnit)}`,money(quote.unitCost,currency)),
    metric("Цены на дату",quote.date)
  );
  $("quote-breakdown").replaceChildren(...quote.rows.map(row=>buildCostLine(row,currency)));
  const other=$("quote-comparison");
  other.replaceChildren(); other.hidden=!comparison;
  if (comparison) {
    const lines=element("ol","","report-lines");
    lines.setAttribute("aria-label","Состав для сравниваемого количества");lines.setAttribute("role","list");
    lines.append(...comparison.rows.map(row=>buildCostLine(row,currency)));
    other.append(element("h4",`Сравнение: ${amount(comparison.targetQuantity,comparison.targetUnit)}`),
      element("p",`На это количество: ${money(comparison.targetCost,currency)}`,"quote-comparison-amount"),lines);
  }
  $("quote-result").hidden=false;
  status("quote-feedback",quote.missingIngredients.length?
    `Итог пока неизвестен: не найдена цена на дату ${quote.date} для ${quote.missingIngredients.map(item=>item.name).join("; ")}.`:
    "Себестоимость рассчитана по сохранённым ценам. Книга не изменилась.",quote.missingIngredients.length?"warning":"success");
}
function stillCurrent(epoch,revision) { return epoch===workspace.queryEpoch && workspace.state?.revision===revision; }
function makeDownload(blob,name) {
  const url=URL.createObjectURL(blob), a=element("a");
  a.href=url; a.download=name; a.hidden=true; document.body.append(a); a.click(); a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function runQuote(format) {
  if (!workspace.state || workspace.fetchingReport) return;
  const prepared=workspace.report, scope=format==="csv"?prepared?.scope:calcScope();
  if (!scope) return;
  const revision=workspace.state.revision, exporter=$("quote-export");
  const activeAtStart=document.activeElement;
  if (format==="csv" && prepared.revision!==revision) {
    invalidateReport("Данные книги обновились. Рассчитайте стоимость снова.");return;
  }
  if (format!=="csv") invalidateReport();
  const controller=new AbortController(), epoch=++workspace.queryEpoch;
  workspace.queryRequest=controller; workspace.fetchingReport=true;syncQuote();
  status("quote-feedback",format==="csv"?"Готовим CSV для показанного расчёта…":"Считаем по сохранённым данным…","busy");
  try {
    const response=await request("/api/quote",{method:"POST",body:{...scope,revision,...(format==="csv"?{format}:{})},
      raw:format==="csv",signal:controller.signal});
    if (!stillCurrent(epoch,revision)||controller.signal.aborted) return;
    if (format==="csv") {
      makeDownload(response,"cost-recipe-quote.csv");
      status("quote-feedback","CSV скачан. Данные книги не изменены.","success");
    } else {
      workspace.report={scope,revision:response.revision};
      renderQuote(response);
      $("quote-result-title").focus();
    }
  } catch(error) {
    if (!stillCurrent(epoch,revision)||controller.signal.aborted) return;
    if (error.status===409&&error.code==="stale") {
      invalidateReport("Книга изменилась. Загружаем свежие данные; прежний расчёт отозван.");
      if (format==="csv" && (document.activeElement===exporter || document.activeElement===document.body)) $("quote-preview").focus();
      const recheck=workspace.queryEpoch;
      try {
        const updated=await request("/api/state");
        if (recheck!==workspace.queryEpoch) return;
        absorb(updated);
        status("quote-feedback","Книга обновилась. Проверьте параметры и запустите расчёт снова.","warning");
      } catch(_) {
        if (recheck===workspace.queryEpoch) status("quote-feedback","Книга изменилась, но загрузить её не удалось. Нажмите «Обновить книгу».","error");
      }
    } else status("quote-feedback",error.message,"error");
  } finally {
    if (epoch===workspace.queryEpoch) {
      workspace.fetchingReport=false; workspace.queryRequest=null; syncQuote();
      if (format==="csv"&&!exporter.disabled && (document.activeElement===activeAtStart || document.activeElement===document.body)) exporter.focus();
    }
  }
}

const priceChangeLabels = {
  no_price:"Нет цены на обе даты",
  new_price:"Появилась цена",
  superseded:"Другая запись цены",
  unchanged:"Та же запись цены"
};

function syncHistory({resetUnit=false,refreshOptions=false}={}) {
  const selector=$("history-recipe");
  if (!selector) return;
  if (refreshOptions) {
    const recipes=[...(workspace.state?.recipes||[])].sort(byName);
    replaceChoices(selector,recipes.map(row=>[row.id,row.name]),selector.value,"Выберите рецепт");
    selector.disabled=!recipes.length;
  }
  const picked=recipe(selector.value);
  const unit=$("history-unit"), family=inYieldFamily(picked?.yieldUnit), formerUnit=unit.value;
  if (resetUnit || refreshOptions) {
    replaceChoices(unit,family.map(key=>[key,unitLabel(key)]),
      !resetUnit&&family.includes(formerUnit)?formerUnit:picked?.yieldUnit,family.length?null:"Выберите рецепт");
    unit.disabled=!family.length;
  }
  const selectedLabel=$("history-selection");
  if (selectedLabel) {
    selectedLabel.textContent=picked?`Выбран рецепт: ${picked.name}`:"";
    selectedLabel.hidden=!picked||Array.from(picked.name).length<22;
  }
  $("history-preview").disabled=!picked||workspace.history.pending;
  $("history-export").disabled=!workspace.history.prepared||workspace.history.pending;
}
function clearHistory(message="") {
  ++workspace.history.epoch;
  workspace.history.request?.abort(); workspace.history.request=null;
  workspace.history.prepared=null; workspace.history.pending=false;
  if (!$("history-result")) return;
  $("history-result").hidden=true;
  $("history-totals").replaceChildren();
  $("history-list").replaceChildren();
  if ($("history-missing")) { $("history-missing").textContent=""; $("history-missing").hidden=true; }
  status("history-feedback",message,message?"warning":"");
  syncHistory();
}
function readHistoryScope() {
  const recipeId=$("history-recipe").value,fromDate=$("history-from").value,toDate=$("history-to").value;
  const quantity=parseDecimal($("history-quantity").value,3,1000000),unit=$("history-unit").value;
  if (!recipe(recipeId)) { complain("history","Выберите сохранённый рецепт.",$("history-recipe"));return; }
  if (!exactDate(fromDate)) {complain("history","Выберите раннюю дату с 2000 по 2099 год.",$("history-from"));return;}
  if (!exactDate(toDate)) {complain("history","Выберите позднюю дату с 2000 по 2099 год.",$("history-to"));return;}
  if (fromDate>=toDate) {complain("history","Ранняя дата должна быть строго раньше поздней.",$("history-to"));return;}
  if (quantity===null) {complain("history","Укажите положительное количество до миллиона и не более трёх знаков после запятой.",$("history-quantity"));return;}
  if (!unit) {complain("history","Выберите единицу выхода.",$("history-unit"));return;}
  return {recipeId,fromDate,toDate,quantity,unit};
}
function signedMoney(value,currency) {
  if (value===null||value===undefined) return "Неизвестно";
  if (value.startsWith("-") && value!=="-0.00") return "−"+money(value.slice(1),currency);
  return (value==="0.00"||value==="-0.00"?"":"+")+money(value==="-0.00"?"0.00":value,currency);
}
function recordedPrice(price,currency) {
  if (!price) return element("p","Действующая цена не записана.","history-pack");
  const line=element("p","","history-pack"), date=element("time",price.effectiveDate);
  date.dateTime=price.effectiveDate;
  line.append("Упаковка: ",amount(price.packQuantity,price.packUnit)," за ",money(price.amount,currency),", с ",date);
  return line;
}
function renderHistoryLine(row,report) {
  const entry=element("li","","history-price-row");
  const header=element("div","","history-price-head"), badge=element("span",priceChangeLabels[row.status]||"Запись цены","history-price-status");
  badge.dataset.status=row.status;
  header.append(element("strong",row.name),badge);
  const gross=element("p",`Общий расход на расчёт: ${row.grossApproximate?"≈ ":""}${amount(row.grossQuantity,row.grossUnit)}`,"history-gross");
  const pair=element("dl","","history-price-pair");
  for (const [label,date,cost,price] of [
    ["Раньше",report.fromDate,row.fromCost,row.fromPrice],
    ["Позже",report.toDate,row.toCost,row.toPrice]
  ]) {
    const group=metric(`${label} · ${date}`,money(cost,report.currency));
    group.querySelector("dd").append(recordedPrice(price,report.currency));
    pair.append(group);
  }
  pair.append(metric("Разница",signedMoney(row.delta,report.currency)));
  entry.append(header,gross,pair);
  return entry;
}
function displayHistory(report) {
  $("history-result-title").textContent=`${report.recipeName}: ${amount(report.targetQuantity,report.targetUnit)}`;
  $("history-totals").replaceChildren(
    metric(`Раньше · ${report.fromDate}`,money(report.fromCost,report.currency)),
    metric(`Позже · ${report.toDate}`,money(report.toCost,report.currency)),
    metric("Разница",signedMoney(report.delta,report.currency))
  );
  $("history-list").replaceChildren(...report.rows.map(row=>renderHistoryLine(row,report)));
  const unknown=report.fromMissingIngredients.length||report.toMissingIngredients.length;
  if ($("history-missing")) {
    const parts=[];
    for (const [day,items] of [[report.fromDate,report.fromMissingIngredients],[report.toDate,report.toMissingIngredients]]) {
      if (items.length) parts.push(`На ${day} нет цены: ${items.map(row=>row.name).join("; ")}.`);
    }
    $("history-missing").textContent=parts.join(" "); $("history-missing").hidden=!parts.length;
  }
  $("history-result").hidden=false;
  status("history-feedback",unknown?"Часть цен не найдена. Неизвестная себестоимость не считается нулём.":"Один текущий состав, две даты цен. Книга не изменилась.",unknown?"warning":"success");
}
const ownsHistoryRead=(epoch,revision)=>epoch===workspace.history.epoch&&revision===workspace.state?.revision;

async function queryHistory(format) {
  const state=workspace.history;
  if (!workspace.state||state.pending) return;
  const prepared=state.prepared, scope=format==="csv"?prepared?.scope:readHistoryScope();
  if (!scope) return;
  const revision=workspace.state.revision;
  if (format==="csv" && prepared.revision!==revision) { clearHistory("Книга обновилась. Сравните цены заново."); return; }
  if (format!=="csv") clearHistory();
  const controller=new AbortController(), epoch=++state.epoch;
  const anchor=document.activeElement, exportButton=$("history-export");
  const shouldFocus=()=>document.activeElement===anchor || document.activeElement===document.body;
  state.request=controller; state.pending=true; syncHistory();
  status("history-feedback",format==="csv"?"Готовим CSV для показанных дат…":"Сравниваем цены…","busy");
  try {
    const data=await request("/api/quote/history",{method:"POST",
      body:{...scope,revision,...(format==="csv"?{format}:{})},raw:format==="csv",signal:controller.signal});
    if (controller.signal.aborted||!ownsHistoryRead(epoch,revision)) return;
    if (format==="csv") {
      makeDownload(data,"cost-recipe-price-history.csv");
      status("history-feedback","Сравнение скачано. Книга не изменилась.","success");
    } else {
      state.prepared={scope,revision:data.revision};
      displayHistory(data.history);
      if (shouldFocus()&&$("history-panel")?.open) $("history-result-title").focus();
    }
  } catch(error) {
    if (controller.signal.aborted||!ownsHistoryRead(epoch,revision)) return;
    if (error.status===409&&error.code==="stale") {
      const wasFocused=shouldFocus();
      clearHistory("Данные книги изменились. Старое сравнение отозвано.");
      if (format==="csv"&&wasFocused&&$("history-panel")?.open) $("history-preview").focus();
      const awaiting=state.epoch;
      try {
        const updated=await request("/api/state");
        if (state.epoch!==awaiting) return;
        absorb(updated);
        status("history-feedback","Книга обновилась. Указанные даты и количество сохранены в форме. Проверьте и сравните снова.","warning");
      } catch(_) {
        if (state.epoch===awaiting) status("history-feedback","Книга изменилась, но новые данные недоступны. Нажмите «Обновить книгу» и сравните снова.","error");
      }
    } else status("history-feedback",error.message,"error");
  } finally {
    if (state.epoch===epoch) {
      state.pending=false; state.request=null; syncHistory();
      if (format==="csv"&&shouldFocus()&&!exportButton.disabled&&$("history-panel")?.open) exportButton.focus();
    }
  }
}

function scenarioIngredients(recipeId) {
  const catalogue=workspace.state?.recipes||[], recipes=new Map(catalogue.map(row=>[row.id,row]));
  const stack=[recipeId], visited=new Set(), reached=new Set();
  while (stack.length) {
    const current=stack.pop();
    if (visited.has(current)) continue;
    visited.add(current);
    for (const line of recipes.get(current)?.items||[]) {
      if (line.kind==="ingredient") reached.add(line.refId); else stack.push(line.refId);
    }
  }
  return (workspace.state?.ingredients||[]).filter(row=>reached.has(row.id)).sort(byName);
}

function syncScenario({refreshOptions=false, recipeChanged=false, ingredientChanged=false}={}) {
  const selector=$("scenario-recipe");
  if (!selector) return;
  if (refreshOptions) {
    const choices=[...(workspace.state?.recipes||[])].sort(byName);
    replaceChoices(selector,choices.map(row=>[row.id,row.name]),selector.value,"Выберите рецепт");
    selector.disabled=!choices.length;
  }
  const picked=recipe(selector.value), ingredientSelect=$("scenario-ingredient");
  if (refreshOptions||recipeChanged) {
    const yieldFamily=inYieldFamily(picked?.yieldUnit), target=$("scenario-unit");
    const selection=!recipeChanged&&yieldFamily.includes(target.value)?target.value:picked?.yieldUnit;
    replaceChoices(target,yieldFamily.map(key=>[key,unitLabel(key)]),selection,yieldFamily.length?null:"Выберите рецепт");
    target.disabled=!yieldFamily.length;
    const available=picked?scenarioIngredients(picked.id):[], knownId=ingredientSelect.value;
    replaceChoices(ingredientSelect,available.map(item=>[item.id,item.name]),knownId,
      available.length?"Выберите один ингредиент":"Сначала выберите рецепт");
    ingredientSelect.disabled=!available.length;
  }
  const chosen=ingredient(ingredientSelect.value), packUnit=$("scenario-pack-unit");
  if (refreshOptions||recipeChanged||ingredientChanged) {
    const available=families[chosen?.dimension]||[], formerly=packUnit.value;
    const selection=available.includes(formerly)?formerly:available.length===1&&!formerly?available[0]:"";
    replaceChoices(packUnit,available.map(key=>[key,unitLabel(key)]),selection,available.length?"Выберите единицу":"Выберите ингредиент");
    packUnit.disabled=!available.length;
  }
  const longNames=$("scenario-selection");
  if (longNames) {
    const selected=[picked?.name,chosen?.name].filter(Boolean);
    longNames.textContent=selected.length?`Выбрано: ${selected.join(" · ")}`:"";
    longNames.hidden=!selected.some(name=>Array.from(name).length>=22);
  }
  $("scenario-preview").disabled=!picked||!chosen||workspace.scenario.pending;
}

function clearScenario(message="") {
  const view=workspace.scenario;
  ++view.epoch; view.request?.abort(); view.request=null; view.visible=false;view.pending=false;
  if (!$("scenario-result")) return;
  $("scenario-result").hidden=true;
  $("scenario-totals").replaceChildren();
  $("scenario-contributions").replaceChildren();
  if ($("scenario-missing")) { $("scenario-missing").textContent="";$("scenario-missing").hidden=true; }
  status("scenario-feedback",message,message?"warning":"");
  syncScenario();
}
function resetScenario() {
  for (const id of ["scenario-recipe","scenario-date","scenario-quantity","scenario-ingredient","scenario-pack-quantity","scenario-amount"]) $(id).value="";
  echoDate("scenario-date","scenario-date-note");
  syncScenario({recipeChanged:true});
  clearScenario(); $("scenario-recipe").focus();
}
function scenarioScope() {
  const recipeId=$("scenario-recipe").value, date=$("scenario-date").value;
  const quantity=parseDecimal($("scenario-quantity").value,3,1000000),unit=$("scenario-unit").value;
  const ingredientId=$("scenario-ingredient").value, packUnit=$("scenario-pack-unit").value;
  const packQuantity=parseDecimal($("scenario-pack-quantity").value,3,1000000);
  const proposedAmount=parseDecimal($("scenario-amount").value,2,10000000,true);
  const reject=(message,id)=>complain("scenario",message,$(id));
  if (!recipe(recipeId)) return reject("Выберите сохранённый рецепт.","scenario-recipe");
  if (!exactDate(date)) return reject("Укажите дату цен с 2000 по 2099 год.","scenario-date");
  if (quantity===null) return reject("Нужно положительное количество, не более миллиона и до трёх знаков после запятой.","scenario-quantity");
  if (!unit) return reject("Выберите единицу выхода.","scenario-unit");
  if (!ingredient(ingredientId)) return reject("Выберите ингредиент из сохранённого состава.","scenario-ingredient");
  if (packQuantity===null) return reject("Укажите размер пробной упаковки больше нуля, до миллиона.","scenario-pack-quantity");
  if (!packUnit) return reject("Выберите совместимую единицу пробной упаковки.","scenario-pack-unit");
  if (proposedAmount===null) return reject("Пробная цена от 0 до 10 000 000, до двух знаков после запятой.","scenario-amount");
  return {recipeId,date,quantity,unit,proposal:{ingredientId,packQuantity,packUnit,amount:proposedAmount}};
}
function scenarioCard(label,value,price,currency,proposed) {
  const card=element("section","",`scenario-price-card ${proposed?"scenario-price-proposal":"scenario-price-record"}`);
  card.append(element("h4",label),element("p",`Вклад ингредиента: ${money(value,currency)}`,"scenario-contribution-amount"));
  if (!proposed) card.append(recordedPrice(price,currency));
  else card.append(element("p",`Пробная упаковка: ${amount(price.packQuantity,price.packUnit)} за ${money(price.amount,currency)}. Не записана в книгу.`,"scenario-pack-amount"));
  return card;
}
function renderScenario(row) {
  const recorded=row.recordedTotal, projected=row.proposedTotal, currency=row.currency, material=row.ingredient;
  $("scenario-result-title").textContent=`${row.recipeName}: ${amount(row.targetQuantity,row.targetUnit)}`;
  const baseline=metric("По книге",money(recorded,currency)), when=element("time",row.date);
  when.dateTime=row.date;
  baseline.querySelector("dt").append(" · ",when);
  $("scenario-totals").replaceChildren(baseline,
    metric("С пробной ценой",money(projected,currency)),metric("Разница",signedMoney(row.delta,currency)));
  $("scenario-contributions").replaceChildren(
    element("p",`${material.name} · Брутто на выбранное количество: ${material.grossApproximate?"≈ ":""}${amount(material.grossQuantity,material.grossUnit)}`,"scenario-ingredient-gross"),
    scenarioCard("Сохранённая цена",row.recordedContribution,row.recordedPrice,currency,false),
    scenarioCard("Пробная цена",row.proposedContribution,row.proposedPrice,currency,true)
  );
  const gaps=[];
  for(const [label,items] of [["По книге",row.recordedMissingIngredients],["В пробном варианте",row.proposedMissingIngredients]]) {
    if (items.length) gaps.push(`${label} нет цены: ${items.map(item=>item.name).join("; ")}.`);
  }
  if ($("scenario-missing")) {
    $("scenario-missing").textContent=gaps.join(" ");
    $("scenario-missing").hidden=!gaps.length;
  }
  $("scenario-result").hidden=false;
  status("scenario-feedback",gaps.length?
    "Пробная цена не сохранена. Неизвестные стоимости и разница не подставлены нулём.":
    "Это предварительный расчёт. Пробная цена не сохранена и не изменила историю.",gaps.length?"warning":"success");
}
async function runScenario() {
  const view=workspace.scenario;
  if (!workspace.state||view.pending) return;
  const scope=scenarioScope(); if (!scope) return;
  clearScenario();
  const controller=new AbortController(), epoch=++view.epoch, revision=workspace.state.revision;
  const focused=document.activeElement;
  const restoreFocus=()=>{
    if (!$("scenario-panel")?.open||(document.activeElement!==focused&&document.activeElement!==document.body)) return;
    const target=$("scenario-preview");
    if (activeNode(target)) target.focus(); else $("scenario-summary").focus();
  };
  const stillActive=()=>epoch===view.epoch&&revision===workspace.state?.revision&&!controller.signal.aborted;
  view.request=controller; view.pending=true; syncScenario();
  status("scenario-feedback","Проверяем пробную упаковку…","busy");
  try {
    const data=await request("/api/quote/scenario",{method:"POST",body:{...scope,revision},signal:controller.signal});
    if (!stillActive()) return;
    view.visible=true; renderScenario(data.scenario);
    if ($("scenario-panel")?.open&&(document.activeElement===focused||document.activeElement===document.body)) $("scenario-result-title").focus();
  } catch(error) {
    if (!stillActive()) return;
    if (error.status===409&&error.code==="stale") {
      clearScenario("Книга изменилась. Старый результат не применяется.");
      const waiting=view.epoch;
      view.pending=true;syncScenario();
      try {
        const updated=await request("/api/state");
        if (waiting!==view.epoch) return;
        absorb(updated);
        status("scenario-feedback","Книга обновилась. Пробную цену и размер упаковки не меняли; проверьте форму и запустите расчёт снова.","warning");
        restoreFocus();
      } catch(_) {
        if (waiting===view.epoch) status("scenario-feedback","Свежая книга недоступна. Пробные параметры остались в форме.","error");
      } finally {
        if (waiting===view.epoch) {view.pending=false;syncScenario();restoreFocus();}
      }
    } else status("scenario-feedback",error.message,"error");
  } finally { if (epoch===view.epoch) {view.pending=false; view.request=null;syncScenario();} }
}

let prepSequence=0;
const prepRows=()=>[...($("prep-lines")?.children||[])];

function addPrepRow(focus=false) {
  const parent=$("prep-lines");
  if (!parent || parent.children.length>=8) return;
  const serial=++prepSequence, row=element("fieldset","","prep-line");
  const legend=element("legend","Строка","prep-line-legend");
  const selector=element("select","","prep-recipe"); selector.id=`prep-recipe-${serial}`; selector.required=true;
  const quantity=lineNumber("prep-quantity",`prep-quantity-${serial}`,""); quantity.required=true;
  const unit=element("select","","prep-unit"); unit.id=`prep-unit-${serial}`;unit.required=true;
  const remove=element("button","Убрать рецепт","prep-remove action");remove.type="button";

  const caption=element("p","","prep-selection helper");caption.hidden=true;
  row.append(legend,lineField("Рецепт",selector),caption,lineField("Нужное количество",quantity),lineField("Единица",unit),remove);
  selector.addEventListener("change",()=>{
    if (selector.value&&!quantity.value) quantity.value="1";
    renderPrepOptions({changedRow:row});
    clearPrep();
  });
  for (const control of [quantity,unit]) control.addEventListener("input",()=>clearPrep());
  remove.addEventListener("click",()=>{
    const adjacent=(row.nextElementSibling||row.previousElementSibling)?.querySelector(".prep-recipe");
    row.remove();
    renderPrepOptions();clearPrep();
    const target=adjacent||$("prep-lines").querySelector(".prep-recipe")||$("prep-add");
    if (activeNode(target)) target.focus();
  });
  parent.append(row);
  syncPrepRow(row,{catalogueChanged:true});
  renderPrepOptions();
  clearPrep();
  if (focus&&activeNode(selector)) selector.focus();
}

function syncPrepRow(row,{catalogueChanged=false,recipeChanged=false}={}) {
  const catalogue=workspace.state?.recipes||[], select=row.querySelector(".prep-recipe");
  if (catalogueChanged || !select.options.length) {
    replaceChoices(select,[...catalogue].sort(byName).map(item=>[item.id,item.name]),select.value,"Выберите рецепт");
    select.disabled=!catalogue.length;
  }
  const picked=recipe(select.value), unit=row.querySelector(".prep-unit");
  if (catalogueChanged||recipeChanged||!unit.options.length) {
    const compatible=inYieldFamily(picked?.yieldUnit), former=unit.value;
    const previouslyInvalidated=row.dataset.needUnit==="true";
    const needsChoice=!!picked&&!recipeChanged&&(previouslyInvalidated||!!former&&!compatible.includes(former));
    if (needsChoice) row.dataset.needUnit="true"; else delete row.dataset.needUnit;
    replaceChoices(unit,compatible.map(key=>[key,unitLabel(key)]),
      needsChoice?"":!recipeChanged&&compatible.includes(former)?former:picked?.yieldUnit,
      needsChoice?"Выберите новую единицу":compatible.length?null:"Выберите рецепт");
    unit.disabled=!compatible.length;
    unit.onchange=()=>{if (unit.value) delete row.dataset.needUnit;};
  }
}
function renderPrepOptions({catalogueChanged=false,changedRow=null}={}) {
  if (!$("prep-lines")) return;
  const rows=prepRows();
  if ($("prep-empty")) $("prep-empty").hidden=!!rows.length;
  rows.forEach(row=>syncPrepRow(row,{catalogueChanged,recipeChanged:row===changedRow}));
  const chosen=rows.map(row=>row.querySelector(".prep-recipe").value);
  rows.forEach((row,index)=>{
    const selector=row.querySelector(".prep-recipe");
    row.querySelector("legend").textContent=`Рецепт ${index+1}`;
    row.querySelector(".prep-remove").setAttribute("aria-label",`Убрать рецепт ${index+1}`);
    for (const option of selector.options) {
      option.disabled=!!option.value&&option.value!==selector.value&&chosen.includes(option.value);
    }
    const display=row.querySelector(".prep-selection"), selected=recipe(selector.value);
    if (display) {
      display.textContent=selected?`Выбран рецепт: ${selected.name}`:"";
      display.hidden=!selected||Array.from(selected.name).length<22;
    }
  });
  $("prep-add").disabled=rows.length>=8||rows.length>=(workspace.state?.recipes.length||0);
  syncPrepView();
}
function syncPrepView() {
  if (!$("prep-preview")) return;
  const count=prepRows().length;
  $("prep-preview").disabled=workspace.prep.pending||!workspace.state?.recipes.length||!count;
  if ($("prep-clear")) $("prep-clear").disabled=!count;
  $("prep-export").disabled=workspace.prep.pending||!workspace.prep.prepared;
}
function clearPrep(message="") {
  const view=workspace.prep;
  ++view.epoch;view.request?.abort();view.request=null;view.pending=false;view.prepared=null;
  if (!$("prep-result")) return;
  $("prep-result").hidden=true;
  for (const id of ["prep-totals","prep-recipes","prep-ingredients"]) $(id).replaceChildren();
  if ($("prep-missing")) { $("prep-missing").textContent="";$("prep-missing").hidden=true; }
  status("prep-feedback",message,message?"warning":"");syncPrepView();
}
function resetPrep() {
  $("prep-lines").replaceChildren();renderPrepOptions();clearPrep();
  if (activeNode($("prep-add"))) $("prep-add").focus(); else $("prep-date").focus();
}
function prepScope() {
  const date=$("prep-date").value;
  if (!exactDate(date)) return complain("prep","Укажите общую дату цен с 2000 по 2099 год.",$("prep-date"));
  const recipes=[],seen=new Set(),rows=prepRows();
  if (!rows.length) return complain("prep","Добавьте хотя бы один рецепт.",$("prep-add"));
  for (const [index,row] of rows.entries()) {
    const number=index+1, selec=row.querySelector(".prep-recipe"), units=row.querySelector(".prep-unit");
    const qty=row.querySelector(".prep-quantity"), recipeId=selec.value, unit=units.value;
    const quantity=parseDecimal(qty.value,3,1000000);
    if (!recipe(recipeId)) return complain("prep",`Строка ${number}: выберите сохранённый рецепт.`,selec);
    if (seen.has(recipeId)) return complain("prep",`Строка ${number}: этот рецепт уже выбран. Для большего объёма измените его количество.`,selec);
    if (quantity===null) return complain("prep",`Строка ${number}: введите положительное количество до миллиона.`,qty);
    if (!unit) return complain("prep",`Строка ${number}: проверьте новую совместимую единицу.`,units);
    seen.add(recipeId);recipes.push({recipeId,quantity,unit});
  }
  return {date,recipes};
}
function renderPrep(report) {
  const currency=report.currency;
  const total=metric("Общая себестоимость",money(report.total,currency));
  const when=element("time",report.date);when.dateTime=report.date;
  const date=metric("Дата цен","");date.querySelector("dd").append(when);
  $("prep-result-title").textContent="Сводный план заготовок";
  $("prep-totals").replaceChildren(total,metric("Рецептов",String(report.recipeCount)),
    metric("Ингредиентов",String(report.ingredientCount)),date);
  $("prep-recipes").replaceChildren(...report.recipes.map(row=>{
    const item=element("li","","prep-recipe-row");
    item.append(element("strong",row.recipeName),element("span",amount(row.targetQuantity,row.targetUnit)),
      element("strong",money(row.targetCost,currency),"prep-recipe-amount"));
    if (row.missingIngredients.length) item.append(element("p",`Нет цены: ${row.missingIngredients.map(i=>i.name).join("; ")}.`,"prep-row-missing"));
    return item;
  }));
  $("prep-ingredients").replaceChildren(...report.ingredients.map(row=>{
    const item=element("li","","prep-ingredient-row");
    item.append(element("strong",row.name),element("span",(row.grossApproximate?"≈ ":"")+amount(row.grossQuantity,row.grossUnit)),
      element("strong",money(row.cost,currency),"prep-ingredient-amount"));
    const provenance=recordedPrice(row.price,currency);provenance.classList.add("prep-price");
    item.append(provenance);return item;
  }));
  if ($("prep-missing")) {
    $("prep-missing").hidden=!report.missingIngredients.length;
    $("prep-missing").textContent=report.missingIngredients.length?
      `На ${report.date} нет записанной цены: ${report.missingIngredients.map(i=>i.name).join("; ")}. Общий денежный итог неизвестен; расход сырья показан.`:"";
  }
  $("prep-result").hidden=false;
  status("prep-feedback",report.missingIngredients.length?
    "Часть цен отсутствует. Расход рассчитан, общий денежный итог неизвестен.":
    "Сводка рассчитана по текущим сохранённым рецептам. Книга не изменилась.",report.missingIngredients.length?"warning":"success");
}
async function runPrep(format) {
  const view=workspace.prep;
  if (!workspace.state||view.pending) return;
  const revision=workspace.state.revision, report=view.prepared;
  const scope=format==="csv"?report?.scope:prepScope();
  if (!scope) return;
  if (format==="csv"&&report.revision!==revision) {clearPrep("Книга обновилась. Пересчитайте сводку.");return;}
  if (format!=="csv") clearPrep();
  const controller=new AbortController(), epoch=++view.epoch, origin=document.activeElement;
  const stillActive=()=>epoch===view.epoch&&revision===workspace.state?.revision&&!controller.signal.aborted;
  const ownsFocus=()=>$("prep-panel")?.open&&(document.activeElement===origin||document.activeElement===document.body);
  const focusPreview=()=>{
    if (ownsFocus()) {
      if (activeNode($("prep-preview"))) $("prep-preview").focus(); else $("prep-summary").focus();
    }
  };
  view.request=controller; view.pending=true;syncPrepView();
  status("prep-feedback",format==="csv"?"Готовим CSV для показанной сводки…":"Собираем общую сводку…","busy");
  try {
    const data=await request("/api/quote/prep",{method:"POST",
      body:{...scope,revision,...(format==="csv"?{format}:{})},raw:format==="csv",signal:controller.signal});
    if (!stillActive()) return;
    if (format==="csv") {
      makeDownload(data,"cost-recipe-prep.csv");status("prep-feedback","Сводка скачана. Книга не изменилась.","success");
    } else {
      view.prepared={scope,revision:data.revision};renderPrep(data.prep);
      if (ownsFocus()) $("prep-result-title").focus();
    }
  } catch(error) {
    if (!stillActive()) return;
    if (error.status===409&&error.code==="stale") {
      clearPrep("Книга изменилась. Старый результат отозван.");
      const waiting=view.epoch;
      view.pending=true;syncPrepView();
      try {
        const updated=await request("/api/state");
        if (view.epoch!==waiting) return;
        absorb(updated);
        status("prep-feedback","Книга обновилась. Дата, рецепты и количества остались в форме. Проверьте единицы и пересчитайте снова.","warning");
        focusPreview();
      } catch(_) {
        if (view.epoch===waiting) status("prep-feedback","Не удалось обновить книгу. Исходные параметры остались в форме.","error");
      } finally {
        if (view.epoch===waiting) {view.pending=false;syncPrepView();focusPreview();}
      }
    } else status("prep-feedback",error.message,"error");
  } finally {
    if (epoch===view.epoch) {
      view.pending=false;view.request=null;syncPrepView();
      if (format==="csv"&&ownsFocus()&&activeNode($("prep-export"))) $("prep-export").focus();
    }
  }
}

const MAX_PRICE_IMPORT = 256*1024;
const PRICE_IMPORT_HEADER = "ingredientId,effectiveDate,packQuantity,packUnit,amount";
const importStatuses = {new:"Новая запись",duplicate:"Точный повтор",conflict:"Конфликт",invalid:"Ошибка строки"};

function importFile() {return $("price-import-file")?.files?.[0]||null;}
const importText=()=>$("price-import-csv")?.value||"";
const importBytes=text=>new TextEncoder().encode(text).byteLength;
function renderImportCatalogue() {
  const selector=$("price-import-catalog");
  if (!selector) return;
  const rows=[...(workspace.state?.ingredients||[])].sort(byName);
  replaceChoices(selector,rows.map(row=>[row.id,row.name]),selector.value,"Выберите ингредиент по имени");
  selector.disabled=!rows.length;
  syncImportID();
  syncPriceImport();
}
function syncImportID() {
  const row=ingredient($("price-import-catalog")?.value);
  if ($("price-import-id")) $("price-import-id").value=row?.id||"";
  if ($("price-import-copy-id")) $("price-import-copy-id").disabled=!row;
  const fullName=$("price-import-selected-name");
  if (fullName) {
    fullName.textContent=row?.name||"";
    fullName.hidden=!row||Array.from(row.name).length<22;
  }
}
async function selectImportID() {
  const field=$("price-import-id"), value=field?.value;
  if (!value) return;
  // Manual copy must work immediately even if the mobile clipboard request is blocked or never settles.
  field.focus(); field.select();
  status("price-import-feedback","ID выделен. Скопируйте его с помощью Ctrl+C, Cmd+C или меню телефона.","success");
  try {
    await navigator.clipboard.writeText(value);
    if (field.value===value && document.activeElement===field) status("price-import-feedback","ID скопирован.","success");
  } catch(_) {
    // The full ID remains selected for manual copy.
  }
}
function syncPriceImport() {
  const field=$("price-import-file"), textarea=$("price-import-csv");
  if (!field||!textarea) return;
  const file=importFile(), view=workspace.priceImport,prepared=view.prepared, text=importText();
  field.disabled=view.writing;textarea.disabled=view.writing;
  $("price-import-filename").textContent=file?file.name+(view.edited?" · текст изменён":""):text?"Черновик введён вручную":"Файл не выбран";
  $("price-import-preview").disabled=!text.trim()||view.writing||view.pending||view.loadingFile||!workspace.state;
  $("price-import-clear").disabled=(!file&&!text)||view.writing;
  $("price-import-commit").disabled=!prepared?.token||prepared.csv!==text||
    prepared.revision!==workspace.state?.revision||view.pending||view.writing||view.loadingFile;
}
function clearPriceImport(message="",keepDraft=true) {
  const view=workspace.priceImport;
  ++view.epoch;view.request?.abort();view.request=null;view.pending=false;view.prepared=null;view.loadingFile=false;
  if (!$("price-import-result")) return;
  if (!keepDraft) {
    $("price-import-file").value="";$("price-import-csv").value=""; view.edited=false;
  }
  $("price-import-result").hidden=true;
  for (const id of ["price-import-counts","price-import-errors","price-import-rows"]) $(id).replaceChildren();
  status("price-import-feedback",message,message?"warning":"");
  syncPriceImport();
}
async function loadImportFile() {
  const view=workspace.priceImport, file=importFile();
  if (view.writing) return;
  clearPriceImport("",true);
  if (!file) return;
  if (file.size>MAX_PRICE_IMPORT) {
    $("price-import-file").value="";syncPriceImport();
    status("price-import-feedback","Файл больше 256 КиБ. Предыдущий черновик не изменился.","error");
    return;
  }
  const epoch=++view.epoch;
  view.loadingFile=true;syncPriceImport();
  status("price-import-feedback","Загружаем текст CSV в черновик. В книгу ничего не записываем.","busy");
  try {
    const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
    if (epoch!==view.epoch||importFile()!==file) return;
    $("price-import-csv").value=text;view.edited=false;
    status("price-import-feedback","Текст загружен в черновик. Проверьте его отдельной кнопкой.","success");
  } catch(_) {
    if (epoch===view.epoch&&importFile()===file) {
      $("price-import-file").value="";
      status("price-import-feedback","Файл не читается как UTF-8. Предыдущий черновик не изменился.","error");
    }
  } finally {if (epoch===view.epoch) {view.loadingFile=false;syncPriceImport();}}
}
function showImportPreview(preview) {
  const currency=workspace.state.currency;
  $("price-import-counts").replaceChildren(
    metric("Строк в файле",String(preview.total)),metric("Новых строк",String(preview.newCount)),
    metric("Точные повторы",String(preview.duplicateCount)),metric("Конфликты",String(preview.conflictCount)),
    metric("Некорректные строки",String(preview.invalidCount))
  );
  $("price-import-errors").replaceChildren(...preview.errors.map(message=>element("li",message)));
  $("price-import-errors").hidden=!preview.errors.length;
  $("price-import-rows").replaceChildren(...preview.rows.map(row=>{
    const item=element("li","","price-import-row");
    const chip=element("span",importStatuses[row.status]||"Строка","price-import-row-status");chip.dataset.status=row.status;
    item.append(element("strong",`Строка ${row.rowNumber}${row.ingredientName?": "+row.ingredientName:""}`),chip);
    if (row.record) {
      const shown=recordedPrice(row.record,currency);
      shown.classList.add("price-import-candidate");
      item.append(shown);
    }
    if (row.message) item.append(element("p",row.message,"price-import-row-message"));
    return item;
  }));
  $("price-import-result").hidden=false;
  if (preview.invalidCount||preview.conflictCount||preview.errors.length) {
    status("price-import-feedback","В файле есть ошибки или конфликтующие уже записанные цены. Ничего не добавлено; исправьте файл и проверьте его заново.","error");
  } else if (!preview.newCount) {
    status("price-import-feedback","Все цены из файла уже есть в книге. Добавлять нечего.","success");
  } else if (preview.canApply) {
    status("price-import-feedback","Файл проверен. Новые даты будут записаны только после отдельного подтверждения.","success");
  } else status("price-import-feedback","Запись недоступна. Ни одна цена не добавлена.","warning");
}

async function refreshAfterImport(message,stillOwner,recoverFocus) {
  try {
    const state=await request("/api/state");
    if (!stillOwner()) return;
    absorb(state);
    status("price-import-feedback",message,"warning");
    recoverFocus();
  } catch(_) {
    if (stillOwner()) status("price-import-feedback","Связь с книгой не восстановилась. Черновик остался в форме; обновите книгу и проверьте его заново.","error");
  }
}
async function previewPriceImport() {
  const view=workspace.priceImport, csv=importText();
  if (!csv.trim()||view.writing||view.pending||view.loadingFile||!workspace.state) return;
  clearPriceImport("",true);
  if (importBytes(csv)>MAX_PRICE_IMPORT) {
    status("price-import-feedback","Черновик больше 256 КиБ в UTF-8. Разделите его на отдельные CSV.","error");return;
  }
  const revision=workspace.state.revision, epoch=++view.epoch, controller=new AbortController(), origin=document.activeElement;
  const stillOwner=()=>view.epoch===epoch&&importText()===csv&&!controller.signal.aborted;
  const ownsFocus=()=>$("price-import-panel")?.open&&(document.activeElement===origin||document.activeElement===document.body);
  const recoverFocus=()=>{if (ownsFocus()&&activeNode($("price-import-preview"))) $("price-import-preview").focus();};
  view.request=controller;view.pending=true;syncPriceImport();
  status("price-import-feedback","Проверяем черновик; в книгу ничего не записываем…","busy");
  try {
    const result=await request("/api/prices/import/preview",{method:"POST",body:{revision,csv},signal:controller.signal});
    if (!stillOwner()||revision!==workspace.state?.revision) return;
    const marks=result.preview;
    const rawToken=marks.token||result.token;
    const token=marks.canApply&&/^[0-9a-f]{64}$/.test(rawToken||"")?rawToken:null;
    view.prepared=token&&marks.newCount>0?{revision,csv,token}:null;
    showImportPreview(marks);
    if (ownsFocus()) $("price-import-result-title").focus();
  } catch(error) {
    if (!stillOwner()) return;
    if (error.status===409&&error.code==="stale") {
      clearPriceImport("Книга изменилась. Старый результат проверки отозван.",true);
      const waiting=view.epoch;
      view.pending=true;syncPriceImport();
      const awaiting=()=>waiting===view.epoch&&importText()===csv;
      try {
        await refreshAfterImport("Книга обновилась. Черновик сохранён в форме. Проверьте его заново.",awaiting,recoverFocus);
      } finally {
        if (awaiting()) {view.pending=false;syncPriceImport();recoverFocus();}
      }
    } else status("price-import-feedback",error.message,"error");
  } finally {if (view.epoch===epoch) {view.pending=false;view.request=null;syncPriceImport();}}
}
async function commitPriceImport() {
  const view=workspace.priceImport, selected=view.prepared;
  if (!selected || view.pending || view.writing || selected.csv!==importText() || selected.revision!==workspace.state?.revision) return;
  const origin=document.activeElement;
  const ownsFocus=()=>$("price-import-panel")?.open&&(document.activeElement===origin||document.activeElement===document.body);
  view.prepared=null;view.writing=true;syncPriceImport();
  status("price-import-feedback","Добавляем проверенные даты одним действием…","busy");
  try {
    const {state,report}=await request("/api/prices/import",{method:"POST",
      body:{revision:selected.revision,csv:selected.csv,token:selected.token}});
    clearPriceImport("",true);
    absorb(state,"История цен обновлена после вашего подтверждения.");
    status("price-import-feedback",`Добавлено записей: ${report.inserted}. Пропущено точных совпадений: ${report.duplicates}. Старые цены не менялись.`,"success");
  } catch(error) {
    clearPriceImport("",true);
    if (error.status===409&&error.code==="stale") {
      status("price-import-feedback","Книга обновилась после проверки; это сохранение ничего не добавило. Загружаем свежие данные.","warning");
      await refreshAfterImport("Книга обновилась. Черновик остался в форме. Проверьте его заново перед записью.",()=>true,()=>{});
    } else if (!error.status) {
      status("price-import-feedback","Подтверждение записи не получено. Проверяем состояние книги, не повторяя запись.","warning");
      await refreshAfterImport("Возможно, запись уже прошла. Проверьте тот же файл заново; точные совпадения повторно не записываются.",()=>true,()=>{});
    } else status("price-import-feedback",error.message+" Заново проверьте файл перед записью.","error");
  } finally {
    view.writing=false;syncPriceImport();
    if (ownsFocus()&&activeNode($("price-import-preview"))) $("price-import-preview").focus();
  }
}

function listen(id,event,fn) { $(id)?.addEventListener(event,fn); }
function form(id,fn) { listen(id,"submit",event=>{event.preventDefault();fn();}); }
for (const kind of ["ingredient","price","recipe","settings"]) {
  listen(`${kind}-dialog`,"cancel",event=>{event.preventDefault();closeEditor(kind);});
  listen(`${kind}-close`,"click",()=>closeEditor(kind));
  listen(`${kind}-rebase`,"click",()=>{
    if (workspace.draft?.uncertain) reconcileUncertain(workspace.draft);
    else clarifyRebase(kind);
  });
}
form("ingredient-form",submitIngredient);
form("price-form",submitPrice);
form("recipe-form",submitRecipe);
form("settings-form",submitSettings);
form("quote-form",()=>runQuote("json"));
listen("quote-export","click",()=>runQuote("csv"));
listen("reload-state","click",reloadWorkspace);
listen("ingredient-open","click",event=>showIngredient(null,event.currentTarget));
listen("recipe-open","click",event=>showRecipe(null,event.currentTarget));
listen("recipe-add-line","click",()=>appendRecipeLine(true));
listen("settings-open","click",event=>showSettings(event.currentTarget));
listen("ingredients-list","click",event=>{
  const action=event.target.closest("button[data-id]");
  if (!action) return;
  if (action.classList.contains("ingredient-edit")) showIngredient(action.dataset.id,action);
  if (action.classList.contains("ingredient-add-price")) showPrices(action.dataset.id,action);
});
listen("recipes-list","click",event=>{
  const action=event.target.closest("button[data-id]");
  if (!action) return;
  if (action.classList.contains("recipe-edit")) showRecipe(action.dataset.id,action);
  if (action.classList.contains("recipe-quote")) {
    $("quote-recipe").value=action.dataset.id;
    if (!$("quote-quantity").value) $("quote-quantity").value="1";
    syncQuote({resetUnit:true});invalidateReport();
    $("quote-heading").focus();
  }
});
listen("quote-recipe","change",()=>{
  if ($("quote-recipe").value && !$("quote-quantity").value) $("quote-quantity").value="1";
  syncQuote({resetUnit:true});invalidateReport();
});
for (const id of ["quote-date","quote-quantity","quote-unit","quote-compare","quote-compare-quantity","quote-compare-unit"]) {
  listen(id,"input",()=>{
    if (id==="quote-date") echoDate("quote-date","quote-date-note");
    invalidateReport();
  });
}
document.querySelector("[data-history-nav]")?.addEventListener("click",event=>{
  if (event.button||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey) return;
  const panel=$("history-panel"),summary=$("history-summary");
  if (panel&&summary) {panel.open=true; summary.focus({preventScroll:true});}
});
form("history-form",()=>queryHistory("json"));
listen("history-export","click",()=>queryHistory("csv"));
listen("history-recipe","change",()=>{
  if ($("history-recipe").value&&!$("history-quantity").value) $("history-quantity").value="1";
  syncHistory({resetUnit:true});clearHistory();
});
for (const id of ["history-from","history-to","history-quantity","history-unit"]) {
  listen(id,"input",()=>{
    if (id==="history-from"||id==="history-to") echoDate(id,id+"-note");
    clearHistory();
  });
}
listen("history-panel","toggle",()=>{
  if (!$("history-panel").open&&workspace.history.pending) clearHistory("Сравнение отменено. Даты и количество остались в форме.");
});
document.querySelector("[data-scenario-nav]")?.addEventListener("click",event=>{
  if (event.button||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey) return;
  const panel=$("scenario-panel"),summary=$("scenario-summary");
  if (panel&&summary) {panel.open=true; summary.focus({preventScroll:true});}
});
form("scenario-form",runScenario);
listen("scenario-clear","click",resetScenario);
listen("scenario-recipe","change",()=>{
  if ($("scenario-recipe").value&&!$("scenario-quantity").value) $("scenario-quantity").value="1";
  syncScenario({recipeChanged:true});clearScenario();
});
listen("scenario-ingredient","change",()=>{syncScenario({ingredientChanged:true});clearScenario();});
for (const id of ["scenario-date","scenario-quantity","scenario-unit","scenario-pack-quantity","scenario-pack-unit","scenario-amount"]) {
  listen(id,"input",()=>{
    if (id==="scenario-date") echoDate(id,"scenario-date-note");
    clearScenario();
  });
}
listen("scenario-panel","toggle",()=>{
  if (!$("scenario-panel").open&&workspace.scenario.pending) clearScenario("Пробный расчёт отменён. Значения остались в форме.");
});
document.querySelector("[data-prep-nav]")?.addEventListener("click",event=>{
  if (event.button||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey) return;
  const panel=$("prep-panel"),summary=$("prep-summary");
  if (panel&&summary) {panel.open=true; summary.focus({preventScroll:true});}
});
form("prep-form",()=>runPrep("json"));
listen("prep-export","click",()=>runPrep("csv"));
listen("prep-clear","click",resetPrep);
listen("prep-add","click",()=>addPrepRow(true));
listen("prep-date","input",()=>{echoDate("prep-date","prep-date-note");clearPrep();});
listen("prep-panel","toggle",()=>{
  if (!$("prep-panel").open&&workspace.prep.pending) clearPrep("Сводка отменена. Дата и рецепты остались в форме.");
});
document.querySelector("[data-price-import-nav]")?.addEventListener("click",event=>{
  if (event.button||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey) return;
  const panel=$("price-import-panel"),summary=$("price-import-summary");
  if (panel&&summary) {panel.open=true; summary.focus({preventScroll:true});}
});
listen("price-import-catalog","change",syncImportID);
listen("price-import-copy-id","click",selectImportID);
listen("price-import-template","click",()=>makeDownload(new Blob([PRICE_IMPORT_HEADER+"\r\n"],{type:"text/csv;charset=utf-8"}),"cost-recipe-price-template.csv"));
listen("price-import-file","change",loadImportFile);
listen("price-import-csv","input",()=>{if (workspace.priceImport.loadingFile) $("price-import-file").value="";workspace.priceImport.edited=true;clearPriceImport("",true);});
listen("price-import-clear","click",()=>{clearPriceImport("",false);$("price-import-file").focus();});
form("price-import-form",previewPriceImport);
listen("price-import-commit","click",commitPriceImport);
listen("price-import-panel","toggle",()=>{
  if (!$("price-import-panel").open&&workspace.priceImport.pending&&!workspace.priceImport.writing) clearPriceImport("Проверка отменена. Черновик остаётся в форме.",true);
});
listen("price-date","input",()=>echoDate("price-date","price-date-note"));
if ($("quote-date") && exactDate(today())) { $("quote-date").value=today();echoDate("quote-date","quote-date-note"); }
reloadWorkspace();
