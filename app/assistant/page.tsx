"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { BookOpen, Sparkles, Star, X, Wand2, Loader2, Menu, Languages, Lock, Trash2 } from "lucide-react";
import { useLanguage } from "@/components/LanguageContext";
import { useApiKeys } from "@/components/ApiKeyContext";
import WordCard from "@/components/features/WordCard";
import type { SentenceAnalysis } from "@/lib/prompts";

type Memory = { id: number; source: string; tags: string[]; analysis: SentenceAnalysis; created_at: string; starred: boolean };
type Topic = { tag: string; lesson_ids: number[]; lesson_count: number; example: string; current: boolean };
type Result = { answer: string; analysis: SentenceAnalysis | null; memories: Memory[]; grammar_map: { category: string; tags: Topic[] }[]; saved_id: number | null; saved_starred?: boolean };
const surface = "bg-white/90 backdrop-blur-xl rounded-[2rem] border border-black/[0.04] shadow-[0_8px_30px_rgb(0,0,0,0.04)]";
const pill = "inline-flex items-center gap-2 rounded-full bg-slate-100 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-blue-50 hover:text-blue-600 disabled:opacity-50";

async function call(body: object) {
  const res = await fetch("/api/assistant", { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "请求失败");
  return data;
}
function AnalysisView({ analysis }: { analysis: SentenceAnalysis }) {
  const { uiLang } = useLanguage();
  const en = uiLang === "en";
  return <div>{analysis.correctedSentence && <p className="mb-4 text-sm text-slate-500">{en ? "Spelling correction: " : "拼写修正："}{analysis.correctedSentence}</p>}
    <div className="flex flex-wrap items-start gap-x-10 gap-y-7 pb-5">{analysis.words.map((word, i) => <WordCard key={i} word={word} uiLang={uiLang} />)}</div>
    <div className="mt-3 border-t border-slate-100 pt-5 text-center"><p className="mb-2 text-xs font-medium uppercase tracking-widest text-slate-400">{en ? "Translation" : "整句意译"}</p><p className="text-lg font-medium text-slate-700">{analysis.overallTranslation}</p></div>
  </div>;
}
function GrammarMap({ result }: { result: Result }) {
  const { uiLang } = useLanguage();
  const en = uiLang === "en";
  return <div className="space-y-4">{!result.grammar_map.length && <p className="text-sm text-slate-500">{en ? "No grammar records yet." : "还没有语法记录。"}</p>}{result.grammar_map.map(g => <section key={g.category}><h3 className="mb-2 text-sm font-bold text-slate-700">{g.category}</h3><div className="space-y-2">{g.tags.map(t => <div key={t.tag} className="rounded-2xl bg-slate-50 p-3 text-sm"><span className="font-mono font-bold text-blue-600">{t.tag}</span> <span className="text-slate-500">· {t.lesson_count} {en ? "records" : "条记录"} {t.current && (en ? "· Current sentence" : "· 当前句子")}</span><p className="mt-1 text-slate-600">{t.example} {t.lesson_ids.slice(0,5).map(i => `[M${i}]`).join(" ")}</p></div>)}</div></section>)}<p className="text-xs text-slate-400">{en ? "Tag frequency does not measure mastery." : "标签出现次数不等于掌握程度。"}</p></div>;
}
export default function AssistantPage() {
  const [text, setText] = useState("");
  const [goal, setGoal] = useState("");
  const [lang, setLang] = useState("zh-all");
  const { uiLang, setUiLang } = useLanguage();
  const { getApiKey, setApiKey, clearApiKey } = useApiKeys();
  const en = uiLang === "en";
  const tr = (zh: string, english: string) => en ? english : zh;
  const [settings, setSettings] = useState(false);
  useEffect(() => {
    function sync() {
      try {
        const config = JSON.parse(localStorage.getItem("linguisnap_config") || "{}");
        setLang(["zh-all", "en-all", "zh-parse-en-trans"].includes(config.lang) ? config.lang : (uiLang === "en" ? "en-all" : "zh-all"));
      } catch { setLang(uiLang === "en" ? "en-all" : "zh-all"); }
    }
    sync();
    window.addEventListener("ui_lang_changed", sync);
    return () => window.removeEventListener("ui_lang_changed", sync);
  }, [uiLang]);
  function changeLang(value: string) {
    setLang(value);
    try {
      const config = JSON.parse(localStorage.getItem("linguisnap_config") || "{}");
      delete config.apiKey; delete config.keys; delete config.encryptedKey;
      localStorage.setItem("linguisnap_config", JSON.stringify({ ...config, lang: value }));
    } catch { /* preference remains in React state */ }
  }
  const [save, setSave] = useState(false);
  const [busy, setBusy] = useState(false);
  const [starring, setStarring] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [source, setSource] = useState("");
  const [starred, setStarred] = useState(false);
  const [isAssistant, setIsAssistant] = useState(false);
  const [error, setError] = useState("");
  const [drawer, setDrawer] = useState<"notebook" | "map" | null>(null);
  const [query, setQuery] = useState("");
  const [onlyStars, setOnlyStars] = useState(false);
  const [notebook, setNotebook] = useState<Result | null>(null);
  const [nbBusy, setNbBusy] = useState(false);
  const [nbError, setNbError] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault(); if (!text.trim() && !goal.trim()) return;
    const apiKey = getApiKey("deepseek").trim();
    if (!apiKey) { setError(tr("请在菜单中输入 DeepSeek API Key。", "Enter your DeepSeek API key in the menu.")); setSettings(true); return; }
    setBusy(true); setError(""); setResult(null); setStarred(false);
    const mode = goal.trim() ? "assistant" : "analyze";
    const submittedSource = text.trim();
    try { const data: Result = await call({ mode, engine: "agent", text: submittedSource, goal, lang, save, apiKey }); setSource(submittedSource); setIsAssistant(mode === "assistant"); setResult(data); setStarred(!!data.saved_starred); }
    catch (e) { setError(e instanceof Error ? e.message : "请求失败"); } finally { setBusy(false); }
  }
  async function loadNotebook(kind: "notebook" | "map", q = query, stars = onlyStars) {
    setNbBusy(true); setNbError(""); setNotebook(null);
    try { setNotebook(await call({ mode: kind === "map" ? "map" : "recall", goal: q, starred_only: stars, lang })); }
    catch (e) { setNbError(e instanceof Error ? e.message : "读取失败"); } finally { setNbBusy(false); }
  }
  function open(kind: "notebook" | "map") { setDrawer(kind); void loadNotebook(kind); }
  function updateMemory(id: number, value: boolean) {
    const update = (r: Result | null): Result | null => r && ({ ...r, memories: r.memories.map(m => m.id === id ? { ...m, starred: value } : m) });
    setResult(update); setNotebook(update);
  }
  async function toggleCurrent() {
    if (!result?.analysis || !source || starring) return;
    setStarring(true); setError("");
    try {
      const data = await call({ mode: "star", lesson_id: result.saved_id ?? undefined, starred: !starred, ...(result.saved_id === null ? { source, analysis: result.analysis } : {}) });
      setStarred(data.starred); setResult(old => old && ({ ...old, saved_id: data.id, saved_starred: data.starred })); updateMemory(data.id, data.starred);
    } catch (e) { setError(e instanceof Error ? e.message : "星标失败"); } finally { setStarring(false); }
  }
  async function toggleMemory(m: Memory) {
    if (starring) return; setStarring(true); setNbError(""); setError("");
    try { const data = await call({ mode: "star", lesson_id: m.id, starred: !m.starred }); updateMemory(m.id, data.starred); if (result?.saved_id === m.id) setStarred(data.starred); if (drawer === "notebook" && onlyStars) await loadNotebook("notebook"); }
    catch (e) { const msg = e instanceof Error ? e.message : "星标失败"; setNbError(msg); setError(msg); } finally { setStarring(false); }
  }
  function MemoryList({ rows }: { rows: Memory[] }) {
    return <div className="space-y-3">{rows.map(m => <div key={m.id} className="rounded-2xl border border-slate-100 p-4"><div className="flex items-start justify-between gap-3"><div><p className="font-semibold text-slate-800">{m.source}</p><p className="mt-1 text-xs text-slate-400">M{m.id} · {m.tags.join(" · ")}</p></div><button type="button" disabled={starring} title={m.starred ? tr("取消星标", "Remove star") : tr("加入星标", "Star sentence")} aria-label={m.starred ? tr("取消星标", "Remove star") : tr("加入星标", "Star sentence")} aria-pressed={m.starred} onClick={() => toggleMemory(m)} className="rounded-full p-2 hover:bg-amber-50"><Star size={20} className={m.starred ? "fill-amber-400 text-amber-500" : "text-slate-300"} /></button></div><details className="mt-3"><summary className="cursor-pointer text-xs font-semibold text-blue-600">{tr("查看词素解析", "View morpheme analysis")}</summary><div className="mt-4"><AnalysisView analysis={m.analysis} /></div></details></div>)}</div>;
  }
  return <main className="min-h-screen bg-[#f5f5f7] text-slate-900 selection:bg-blue-200"><div className="mx-auto max-w-5xl space-y-8 px-6 py-10">
    <header className="flex flex-wrap items-center justify-between gap-4"><Link href="/" className="group"><div className="flex items-center gap-2"><Sparkles size={24} className="text-blue-600"/><h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">LinguiSnap</h1></div><p className="ml-8 mt-1 text-sm text-slate-500">{tr("你的语言学习助手", "Your language learning assistant")}</p></Link><div className="flex flex-wrap gap-2"><button className={pill} disabled={nbBusy} onClick={() => open("notebook")}><BookOpen size={16}/> {tr("生句本", "Notebook")}</button><button className={pill} disabled={nbBusy} onClick={() => open("map")}>{tr("语法地图", "Grammar map")}</button><button type="button" className={pill} onClick={() => setSettings(true)}><Menu size={16}/> {tr("菜单", "Menu")}</button></div></header>
    <form onSubmit={submit} className={surface + " p-2"}>
      <textarea className="h-32 w-full resize-y bg-transparent p-6 text-lg font-medium leading-relaxed text-slate-700 outline-none placeholder:text-slate-300" placeholder={tr("输入想学的句子，例如 Ich habe gestern Deutsch gelernt.", "Enter a sentence, e.g. Ich habe gestern Deutsch gelernt.")} value={text} onChange={e => setText(e.target.value)} maxLength={1200}/>
      <div className="mx-5 border-t border-slate-100 pt-3"><textarea className="w-full resize-y bg-transparent px-1 py-2 text-sm leading-relaxed outline-none placeholder:text-slate-400" rows={2} placeholder={tr("还想了解什么？（可选）例如：和之前学过的过去时比较。", "What would you like to learn? (Optional) e.g. Compare with my past-tense examples.")} value={goal} onChange={e => setGoal(e.target.value)} maxLength={800}/></div>
      <div className="flex flex-wrap items-center justify-between gap-4 px-4 pb-4 pt-2"><div className="flex flex-wrap items-center gap-3 text-xs text-slate-500"><select aria-label={tr("输出语言", "Output language")} className="rounded-full bg-slate-50 p-2" value={lang} onChange={e => changeLang(e.target.value)}><option value="zh-all">{tr("中文", "Chinese")}</option><option value="en-all">English</option><option value="zh-parse-en-trans">{tr("中文解析 + English", "Chinese analysis + English translation")}</option></select><label className="flex items-center gap-1"><input type="checkbox" checked={save} onChange={e => setSave(e.target.checked)}/> {tr("保存普通学习记录", "Save to learning history")}</label></div><button disabled={busy || starring || (!text.trim() && !goal.trim())} className="flex items-center gap-2 rounded-full bg-slate-900 px-7 py-3 text-sm font-bold text-white shadow-lg shadow-slate-900/20 disabled:opacity-50">{busy ? <Loader2 className="animate-spin" size={18}/> : <Wand2 size={18}/>} {busy ? tr("正在分析…", "Analyzing…") : goal.trim() ? tr("询问助手", "Ask assistant") : tr("解析", "Analyze")}</button></div>
    </form>
    {error && <p role="alert" className="rounded-2xl bg-red-50 p-4 text-sm text-red-600">{error}</p>}
    {result && <div className="space-y-5">
      {result.analysis && <section className={surface + " px-5 pb-8 pt-6 sm:px-10"}><div className="mb-5 flex items-center justify-between gap-2"><p className="text-xs font-semibold uppercase tracking-widest text-slate-400">{tr("词素解析", "Morpheme analysis")}</p><button disabled={starring || busy} type="button" aria-pressed={starred} onClick={toggleCurrent} className={pill}><Star size={18} className={starred ? "fill-amber-400 text-amber-500" : "text-slate-400"}/>{starred ? tr("已星标", "Starred") : tr("加入生句本", "Add to notebook")}</button></div><AnalysisView analysis={result.analysis}/></section>}
      {(isAssistant || !result.analysis) && <section className={surface + " p-6 sm:p-8"}><p className="mb-3 flex items-center gap-2 text-sm font-bold text-blue-600"><Sparkles size={16}/> LinguiSnap Assistant</p><p className="whitespace-pre-wrap text-[15px] leading-7 text-slate-700">{result.answer}</p></section>}
      {result.memories.length > 0 && <details className={surface + " p-5"}><summary className="cursor-pointer text-sm font-semibold text-slate-600">{tr("相关学习记录", "Related lessons")} · {result.memories.length}</summary><div className="mt-4"><MemoryList rows={result.memories}/></div></details>}
      {result.grammar_map.length > 0 && <details className={surface + " p-5"}><summary className="cursor-pointer text-sm font-semibold">{tr("相关语法地图", "Related grammar map")}</summary><div className="mt-4"><GrammarMap result={result}/></div></details>}
    </div>}
  </div>
  {drawer && <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/25 p-4 backdrop-blur-sm" onClick={() => setDrawer(null)}><section role="dialog" aria-modal="true" aria-label={drawer === "notebook" ? tr("生句本", "Notebook") : tr("语法地图", "Grammar map")} onClick={e => e.stopPropagation()} className={surface + " max-h-[85vh] w-full max-w-3xl overflow-y-auto p-6 sm:p-8"}><div className="mb-5 flex items-center justify-between"><h2 className="text-xl font-bold">{drawer === "notebook" ? tr("我的生句本", "My notebook") : tr("我的语法地图", "My grammar map")}</h2><button aria-label={tr("关闭", "Close")} className={pill} onClick={() => setDrawer(null)}><X size={18}/></button></div>
    {drawer === "notebook" && <form className="mb-5 space-y-3" onSubmit={e => { e.preventDefault(); void loadNotebook("notebook"); }}><div className="flex gap-2"><input value={query} onChange={e => setQuery(e.target.value)} placeholder={tr("搜索句子或语法标签（如 PST）", "Search sentences or tags (e.g. PST)")} className="min-w-0 flex-1 rounded-full bg-slate-100 px-4 py-3 text-sm outline-none" maxLength={180}/><button className={pill} disabled={nbBusy}>{tr("搜索", "Search")}</button></div><div className="flex gap-2">{[false,true].map(v => <button key={String(v)} type="button" disabled={nbBusy} className={pill + (onlyStars === v ? " !bg-blue-50 !text-blue-600" : "")} onClick={() => {setOnlyStars(v); void loadNotebook("notebook", query, v);}}>{v ? tr("★ 星标", "★ Starred") : tr("最近记录", "Recent")}</button>)}</div></form>}
    {nbBusy && <p className="text-sm text-slate-500">{tr("读取中…", "Loading…")}</p>}{nbError && <p role="alert" className="text-sm text-red-600">{nbError}</p>}{notebook && (drawer === "notebook" ? notebook.memories.length ? <MemoryList rows={notebook.memories}/> : <p className="text-sm text-slate-500">{tr("没有匹配的记录。", "No matching lessons.")}</p> : <GrammarMap result={notebook}/>)}
  </section></div>}
  {settings && <div className="fixed inset-0 z-50 bg-slate-900/30 backdrop-blur-sm" onClick={() => setSettings(false)}>
    <aside role="dialog" aria-modal="true" aria-label={tr("菜单", "Menu")} onClick={e => e.stopPropagation()} className="absolute right-0 top-0 h-full w-full max-w-[400px] overflow-y-auto bg-white p-6 shadow-2xl">
      <div className="mb-6 flex items-center justify-between border-b border-slate-100 pb-4"><h2 className="text-lg font-bold">{tr("菜单", "Menu")}</h2><button className={pill} aria-label={tr("关闭", "Close")} onClick={() => setSettings(false)}><X size={18}/></button></div>
      <div className="grid grid-cols-2 gap-3"><button className={pill} onClick={() => setUiLang(en ? "zh" : "en")}><Languages size={16}/>{en ? "切换至中文" : "Switch to EN"}</button><Link className={pill} href="/tutorial" onClick={() => setSettings(false)}><BookOpen size={16}/>{tr("使用教程", "Tutorial")}</Link></div>
      <div className="mt-6 space-y-3"><label className="block text-xs font-bold uppercase text-slate-400" htmlFor="assistant-output">{tr("输出语言偏好", "Output preference")}</label><select id="assistant-output" className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm" value={lang} onChange={e => changeLang(e.target.value)}><option value="zh-all">{tr("中文解析与翻译", "Chinese parsing & translation")}</option><option value="en-all">{tr("英文解析与翻译", "English parsing & translation")}</option><option value="zh-parse-en-trans">{tr("中文解析 + 英语意译", "Chinese parsing + English translation")}</option></select></div>
      <div className="mt-6 space-y-3 border-t border-slate-100 pt-5"><p className="text-xs font-bold uppercase text-slate-400">{tr("模型与 API Key", "Model & API key")}</p><p className="rounded-xl bg-slate-50 p-3 text-sm font-semibold">DeepSeek Flash</p>
        <p className="text-sm font-medium text-slate-700">{tr("专业模式 · 使用自己的 Key (BYOK)", "Pro mode · Bring your own key (BYOK)")}</p>
        <div className="flex items-center gap-2 rounded-xl border border-slate-200 p-3"><Lock size={16} className="text-slate-400"/><input type="password" autoComplete="off" aria-label="DeepSeek API Key" placeholder="DeepSeek API Key" value={getApiKey("deepseek")} onChange={e => setApiKey("deepseek", e.target.value)} className="min-w-0 flex-1 bg-transparent font-mono text-sm outline-none"/><button type="button" aria-label={tr("清除 Key", "Clear key")} onClick={() => clearApiKey("deepseek")}><Trash2 size={16}/></button></div>
        <p className="text-xs leading-relaxed text-slate-500">{tr("个人 Key 仅保留在页面会话内，请求时传给后端和 DeepSeek；刷新后需要重新输入。", "Your personal key lives only in this page session and is sent to the backend and DeepSeek for requests. Re-enter it after refreshing.")}</p></div>
      <button className="mt-6 w-full rounded-xl bg-slate-900 py-3 text-sm font-bold text-white" onClick={() => setSettings(false)}>{tr("完成", "Done")}</button>
      <p className="mt-5 text-xs leading-relaxed text-slate-400">{tr("生句本保存在本次私有服务的数据库中。模型请求会将输入及选中的学习记录发送给 DeepSeek。", "Your notebook is stored in this private instance’s database. Model requests send input and selected lessons to DeepSeek.")}</p>
    </aside></div>}
  </main>;
}
