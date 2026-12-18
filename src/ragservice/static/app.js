"use strict";
// Knowledge Assistant UI. No framework, no build step. All server text is inserted with
// textContent / createElement (never innerHTML), so document or answer content can't inject HTML.

const $ = (sel) => document.querySelector(sel);
const KEY = "rag_api_key";
const LANG = "rag_lang";
const state = {
  key: sessionStorage.getItem(KEY), me: null, history: [], busy: false, services: [],
  lang: localStorage.getItem(LANG) || "ja",
};

// ------------------------------------------------------------------ i18n
const I18N = {
  ja: {
    appName: "ABLENET サポートアシスタント", loginLead: "公式サイトと社内資料をもとに、出典付きで回答します。",
    apiKey: "APIキー", signIn: "サインイン", loginHint: "キーは管理者から受け取ってください。このタブを閉じると消去されます。",
    invalidKey: "APIキーが正しくありません。", expired: "セッションの有効期限が切れました。もう一度サインインしてください。",
    tabChat: "チャット", tabAdmin: "管理", signOut: "サインアウト",
    welcomeTitle: "何をお調べしますか？", welcomeLead: "アクセスできる資料だけを根拠に回答し、出典を表示します。",
    examples: ["VPSの解約方法を教えてください", "Windows VPSのプランと料金は？", "無料試用は何日間ですか？", "支払い方法には何がありますか？"],
    allServices: "すべてのサービス", askPlaceholder: "質問を入力…（Enterで送信、Shift+Enterで改行）", send: "送信",
    newChat: "新しいチャット", disclaimer: "回答は誤っている場合があります。重要な判断の前に出典をご確認ください。",
    sources: "出典", close: "閉じる", sourcesHint: "選択した回答の出典がここに表示されます。", noSources: "この回答は資料を使用していません。",
    showMore: "続きを表示", showLess: "閉じる", page: "ページ", asOf: "時点", openPage: "ページを開く",
    helpful: "役に立った", notHelpful: "役に立たなかった", copy: "コピー", copied: "コピーしました",
    feedbackPrompt: "どこが良くなかったですか？（任意）", thanks: "フィードバックありがとうございます", nSources: "件の出典",
    rateLimited: "短時間に質問が多すぎます。1分ほどお待ちください。",
    documents: "ドキュメント", upload: "ファイルを追加", reindex: "再インデックス", crawl: "サイトを取得して更新",
    dropzone: "PDF・TXT・MD・CSV・JSON ファイルをここにドロップして追加", colFile: "ファイル", colTitle: "タイトル",
    colService: "サービス", colAccess: "公開範囲", colChunks: "チャンク", colStatus: "状態", colUpdated: "更新日時",
    recentQuestions: "最近の質問", refresh: "更新", colTime: "日時", colUser: "ユーザー", colQuestion: "質問",
    colLatency: "応答時間", colCost: "コスト", colFeedback: "評価", delete: "削除",
    noDocs: "ドキュメントがありません。ファイルを追加するか「サイトを取得して更新」を実行してください。", noQueries: "まだ質問はありません。",
    confirmDelete: "「{0}」をインデックスから削除しますか？\nファイル自体は残るため、次回の再インデックスで再登録されます。",
    removed: "削除しました", uploading: "{0} をアップロード中…", running: "実行中…（サイト取得は数分かかることがあります）",
    done: "完了: 追加 {added}・更新 {updated}・変更なし {unchanged}・削除 {deleted}・失敗 {failed}",
    crawled: "サイト取得: 新規 {new}・変更 {changed}・削除 {removed}。", failed: "失敗しました: {0}",
    statDocs: "ドキュメント", statChunks: "チャンク", statQuestions: "質問数（7日）", statNotFound: "資料なし（7日）",
    statFeedback: "👍 / 👎（7日）", statLatency: "平均応答時間", statCost: "LLMコスト（7日）", cached: "キャッシュ",
  },
  en: {
    appName: "ABLENET Support Assistant", loginLead: "Answers from the official website and internal documents, with sources.",
    apiKey: "API key", signIn: "Sign in", loginHint: "Ask your administrator for a key. It is kept only for this browser tab.",
    invalidKey: "That API key is not valid.", expired: "Your session has expired. Please sign in again.",
    tabChat: "Chat", tabAdmin: "Admin", signOut: "Sign out",
    welcomeTitle: "What do you want to know?", welcomeLead: "I answer only from the documents you have access to, and show the sources.",
    examples: ["How do I cancel my VPS?", "What Windows VPS plans and prices are there?", "How long is the free trial?", "Which payment methods can I use?"],
    allServices: "All services", askPlaceholder: "Ask a question… (Enter to send, Shift+Enter for a new line)", send: "Send",
    newChat: "New chat", disclaimer: "Answers can be wrong. Check the sources for important decisions.",
    sources: "Sources", close: "Close", sourcesHint: "Sources for the selected answer appear here.", noSources: "This answer used no documents.",
    showMore: "Show more", showLess: "Show less", page: "page", asOf: "as of", openPage: "Open page",
    helpful: "Helpful", notHelpful: "Not helpful", copy: "Copy", copied: "Copied",
    feedbackPrompt: "What was wrong with this answer? (optional)", thanks: "Thanks for the feedback", nSources: "sources",
    rateLimited: "Too many questions in a short time. Please wait a minute.",
    documents: "Documents", upload: "Upload file", reindex: "Re-index", crawl: "Crawl website & update",
    dropzone: "Drop PDF, TXT, MD, CSV or JSON files here to add them", colFile: "File", colTitle: "Title",
    colService: "Service", colAccess: "Access", colChunks: "Chunks", colStatus: "Status", colUpdated: "Updated",
    recentQuestions: "Recent questions", refresh: "Refresh", colTime: "Time", colUser: "User", colQuestion: "Question",
    colLatency: "Latency", colCost: "Cost", colFeedback: "Feedback", delete: "Delete",
    noDocs: "No documents yet. Upload a file or run “Crawl website & update”.", noQueries: "No questions yet.",
    confirmDelete: "Remove \"{0}\" from the index?\nThe file stays on disk, so the next re-index adds it back.",
    removed: "Document removed", uploading: "Uploading {0}…", running: "Running… (crawling the website can take a few minutes)",
    done: "Done: {added} added, {updated} updated, {unchanged} unchanged, {deleted} removed, {failed} failed.",
    crawled: "Crawl: {new} new, {changed} changed, {removed} removed. ", failed: "Failed: {0}",
    statDocs: "Documents", statChunks: "Chunks", statQuestions: "Questions (7d)", statNotFound: "Not found (7d)",
    statFeedback: "👍 / 👎 (7d)", statLatency: "Avg latency", statCost: "LLM cost (7d)", cached: "cached",
  },
};

function t(key, args) {
  let s = (I18N[state.lang] || I18N.ja)[key] ?? I18N.en[key] ?? key;
  if (Array.isArray(args)) args.forEach((a, i) => { s = s.replace(`{${i}}`, a); });
  else if (args) for (const [k, v] of Object.entries(args)) s = s.replace(`{${k}}`, v ?? 0);
  return s;
}

function applyLang() {
  document.documentElement.lang = state.lang;
  document.title = t("appName");
  document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t(n.dataset.i18n); });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((n) => { n.placeholder = t(n.dataset.i18nPlaceholder); });
  document.querySelectorAll(".lang-toggle").forEach((b) => { b.textContent = state.lang === "ja" ? "EN" : "日本語"; });
  $("#examples").replaceChildren(...t("examples").map((q) => el("button", { class: "example", type: "button" }, q)));
  if (!$("#sources").children.length) $("#sources-empty").textContent = t("sourcesHint");
}

function toggleLang() {
  state.lang = state.lang === "ja" ? "en" : "ja";
  localStorage.setItem(LANG, state.lang);
  applyLang();
  renderServiceOptions();
  if (!$("#view-admin").hidden) loadAdmin();
}

// ------------------------------------------------------------------ helpers
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
  return node;
}

function safeUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch { return null; }
}

function toast(text) {
  const box = $("#toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.hidden = true), 3500);
}

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body, form } = {}) {
  const headers = { Authorization: `Bearer ${state.key}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: form ?? (body !== undefined ? JSON.stringify(body) : undefined) });
  if (res.status === 401) { signOut(t("expired")); throw new ApiError(401, "Unauthorized"); }
  if (!res.ok) throw new ApiError(res.status, await errorText(res));
  return res;
}

async function errorText(res) {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg).join("; ");
  } catch { /* not JSON */ }
  return `Request failed (${res.status})`;
}

const fmtTime = (s) => (s ? new Date(s).toLocaleString(state.lang === "ja" ? "ja-JP" : undefined) : "");
const fmtUsd = (n) => `$${Number(n || 0).toFixed(4)}`;

// ------------------------------------------------------------------ auth
async function signIn(key) {
  state.key = key;
  const res = await fetch("/v1/me", { headers: { Authorization: `Bearer ${key}` } });
  if (!res.ok) { state.key = null; throw new Error(res.status === 401 ? t("invalidKey") : await errorText(res)); }
  state.me = await res.json();
  sessionStorage.setItem(KEY, key);
  showApp();
}

function signOut(message) {
  sessionStorage.removeItem(KEY);
  Object.assign(state, { key: null, me: null, history: [] });
  $("#app").hidden = true;
  $("#login").hidden = false;
  $("#api-key").value = "";
  const err = $("#login-error");
  err.hidden = !message;
  err.textContent = message || "";
}

function showApp() {
  $("#login").hidden = true;
  $("#app").hidden = false;
  $("#user-name").textContent = `${state.me.name} · ${state.me.groups.join(", ")}`;
  $("#admin-tab").hidden = state.me.role !== "admin";
  switchView("chat");
  loadServices();
  $("#question").focus();
}

function switchView(view) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $("#view-chat").hidden = view !== "chat";
  $("#view-admin").hidden = view !== "admin";
  if (view === "admin") loadAdmin();
}

// ------------------------------------------------------------------ services filter
async function loadServices() {
  try {
    state.services = await (await api("/v1/services")).json();
  } catch { state.services = []; }
  renderServiceOptions();
}

function renderServiceOptions() {
  const select = $("#service");
  const current = select.value;
  select.replaceChildren(el("option", { value: "" }, t("allServices")),
    ...state.services.map((s) => el("option", { value: s.id }, `${s.label} (${s.documents})`)));
  select.value = state.services.some((s) => s.id === current) ? current : "";
  select.hidden = state.services.length < 2;
}

const serviceLabel = (id) => (state.services.find((s) => s.id === id) || {}).label || id || "";

// ------------------------------------------------------------------ answer rendering
// Small, safe markdown subset: paragraphs, - / 1. lists, **bold**, `code`, and [n] citations.
function renderInline(text, onCite) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    if (tok.startsWith("**")) out.push(el("strong", {}, tok.slice(2, -2)));
    else if (tok.startsWith("`")) out.push(el("code", {}, tok.slice(1, -1)));
    else {
      const n = Number(tok.slice(1, -1));
      out.push(el("button", { class: "cite", title: `${t("sources")} ${n}`, onclick: (e) => { e.stopPropagation(); onCite(n); } }, String(n)));
    }
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function renderMarkdown(text, onCite) {
  const frag = document.createDocumentFragment();
  let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*•・]\s*(.*)/);
    const numbered = line.match(/^\s*\d+[.)．]\s+(.*)/);
    if (bullet || numbered) {
      const tag = bullet ? "ul" : "ol";
      if (!list || list.tagName.toLowerCase() !== tag) { list = el(tag); frag.append(list); }
      list.append(el("li", {}, renderInline((bullet || numbered)[1], onCite)));
      continue;
    }
    list = null;
    if (!line.trim()) continue;
    const heading = line.match(/^#{1,6}\s+(.*)/);
    frag.append(heading ? el("p", {}, el("strong", {}, renderInline(heading[1], onCite)))
                        : el("p", {}, renderInline(line, onCite)));
  }
  return frag;
}

// ------------------------------------------------------------------ sources panel
function showSources(msg) {
  document.querySelectorAll(".msg.bot").forEach((m) => m.classList.toggle("selected", m === msg.node));
  const list = $("#sources");
  list.replaceChildren();
  $("#sources-empty").hidden = msg.sources.length > 0;
  $("#sources-empty").textContent = msg.sources.length ? "" : t("noSources");
  for (const s of msg.sources) {
    const cited = !msg.cited || msg.cited.includes(s.n);
    const url = safeUrl(s.url);
    const title = s.title || s.file || "Document";
    const details = [
      s.service ? serviceLabel(s.service) : null,
      s.updated ? `${s.updated} ${t("asOf")}` : null,
      s.page != null ? `${t("page")} ${Number(s.page) + 1}` : null,
    ].filter(Boolean).join(" · ");
    const item = el("li", { class: `source${cited ? "" : " uncited"}`, id: `src-${s.n}` },
      el("div", { class: "source-head" }, el("span", { class: "cite" }, String(s.n)),
        url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", title: t("openPage") }, title) : el("span", {}, title)),
      el("div", { class: "source-file" }, details || s.file || ""),
      el("div", { class: "source-text" }, (s.text || "").replace(/\*\*/g, "")),
      el("button", { class: "more", onclick: (e) => { item.classList.toggle("open"); e.target.textContent = item.classList.contains("open") ? t("showLess") : t("showMore"); } }, t("showMore")));
    list.append(item);
  }
}

function flashSource(msg, n) {
  showSources(msg);
  $("#sources-panel").classList.add("open");  // bottom sheet on small screens; no effect on desktop
  const node = document.getElementById(`src-${n}`);
  if (!node) return;
  node.scrollIntoView({ behavior: "smooth", block: "nearest" });
  node.classList.add("flash");
  setTimeout(() => node.classList.remove("flash"), 1200);
}

// ------------------------------------------------------------------ chat
function addUserMessage(text) {
  $("#welcome").hidden = true;
  $("#messages").append(el("div", { class: "msg user" }, el("div", { class: "bubble" }, text)));
}

function addBotMessage() {
  const msg = { text: "", sources: [], cited: null, queryId: null };
  msg.bubble = el("div", { class: "bubble typing" });
  msg.meta = el("div", { class: "meta" });
  msg.node = el("div", { class: "msg bot" }, msg.bubble, msg.meta);
  msg.node.addEventListener("click", () => showSources(msg));
  $("#messages").append(msg.node);
  return msg;
}

function paint(msg) {
  msg.bubble.replaceChildren(renderMarkdown(msg.text, (n) => flashSource(msg, n)));
  const box = $("#messages");
  box.scrollTop = box.scrollHeight;
}

function addFeedback(msg, usage) {
  if (!msg.queryId) return;
  const send = async (rating, btn) => {
    const comment = rating === -1 ? prompt(t("feedbackPrompt")) || null : null;
    try {
      await api("/v1/feedback", { method: "POST", body: { query_id: msg.queryId, rating, comment } });
      msg.meta.querySelectorAll("button").forEach((b) => b.classList.remove("on"));
      btn.classList.add("on");
      toast(t("thanks"));
    } catch (e) { toast(e.message); }
  };
  const up = el("button", { title: t("helpful"), "aria-label": t("helpful"), onclick: (e) => { e.stopPropagation(); send(1, up); } }, "👍");
  const down = el("button", { title: t("notHelpful"), "aria-label": t("notHelpful"), onclick: (e) => { e.stopPropagation(); send(-1, down); } }, "👎");
  const copy = el("button", { onclick: (e) => { e.stopPropagation(); navigator.clipboard?.writeText(msg.text); toast(t("copied")); } }, t("copy"));
  msg.meta.append(up, down, copy);
  if (msg.sources.length) msg.meta.append(el("span", {}, `${msg.sources.length} ${t("nSources")}`));
  if (usage && usage.cost_usd) msg.meta.append(el("span", {}, `· ${fmtUsd(usage.cost_usd)}`));
}

// Reads a text/event-stream response body and calls onEvent(name, data) for each event.
async function readSSE(res, onEvent) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let name = "message", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      onEvent(name, data ? JSON.parse(data) : null);
    }
  }
}

async function ask(question) {
  if (state.busy) return;
  state.busy = true;
  $("#send").disabled = true;
  addUserMessage(question);
  const msg = addBotMessage();
  const service = $("#service").value;
  let failed = false;
  let usage = null;
  try {
    const res = await api("/v1/ask/stream", { method: "POST", body: {
      question, history: state.history.slice(-10), services: service ? [service] : null } });
    await readSSE(res, (name, data) => {
      if (name === "sources") { msg.sources = data; showSources(msg); }
      else if (name === "token") { msg.text += data.text; paint(msg); }
      else if (name === "done") {
        msg.queryId = data.query_id;
        msg.cited = data.cited || null;
        usage = data.usage;
        if (data.answer) msg.text = data.answer;  // server-cleaned version (invalid citations removed)
      } else if (name === "error") { failed = true; msg.text = data.message; }
    });
  } catch (e) {
    failed = true;
    msg.text = e.status === 429 ? t("rateLimited") : e.message;
  } finally {
    msg.bubble.classList.remove("typing");
    paint(msg);
    if (failed) msg.bubble.classList.add("error");
    else {
      showSources(msg);
      addFeedback(msg, usage);
      state.history.push({ role: "user", content: question }, { role: "assistant", content: msg.text });
    }
    state.busy = false;
    $("#send").disabled = false;
    $("#question").focus();
  }
}

function newChat() {
  state.history = [];
  $("#messages").replaceChildren($("#welcome"));
  $("#welcome").hidden = false;
  $("#sources").replaceChildren();
  $("#sources-empty").hidden = false;
  $("#sources-empty").textContent = t("sourcesHint");
  $("#question").focus();
}

// ------------------------------------------------------------------ admin
function adminMessage(text, isError = false) {
  const m = $("#admin-msg");
  m.hidden = !text;
  m.textContent = text || "";
  m.className = `small ${isError ? "error" : "muted"}`;
}

async function loadAdmin() {
  try {
    const [stats, docs, queries] = await Promise.all([
      api("/v1/admin/stats").then((r) => r.json()),
      api("/v1/admin/documents").then((r) => r.json()),
      api("/v1/admin/queries?limit=50").then((r) => r.json()),
    ]);
    renderStats(stats);
    renderDocs(docs);
    renderQueries(queries);
  } catch (e) { if (e.status !== 401) adminMessage(e.message, true); }
}

function renderStats(s) {
  const w = s.last_7_days || {};
  const cards = [
    [t("statDocs"), s.documents], [t("statChunks"), s.chunks], [t("statQuestions"), w.questions],
    [t("statNotFound"), w.not_found], [t("statFeedback"), `${w.thumbs_up ?? 0} / ${w.thumbs_down ?? 0}`],
    [t("statLatency"), `${w.avg_latency_ms ?? 0} ms`], [t("statCost"), fmtUsd(w.cost_usd)],
  ];
  $("#stat-cards").replaceChildren(...cards.map(([label, value]) =>
    el("div", { class: "card" }, el("div", { class: "label" }, label), el("div", { class: "value" }, String(value ?? 0)))));
}

function statusPill(status) {
  const cls = { indexed: "ok", ok: "ok", failed: "bad", llm_error: "bad", no_evidence: "warn" }[status] || "";
  return el("span", { class: `pill ${cls}` }, status || "");
}

function renderDocs(docs) {
  const rows = docs.map((d) => {
    const url = safeUrl(d.url);
    return el("tr", {},
      el("td", { class: "file" }, url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, d.source) : d.source),
      el("td", {}, d.title || ""),
      el("td", {}, serviceLabel(d.service)),
      el("td", {}, (d.allowed_groups || []).map((g) => el("span", { class: "pill" }, g))),
      el("td", { class: "num" }, String(d.chunk_count ?? 0)),
      el("td", {}, statusPill(d.status), d.error ? el("div", { class: "small error" }, d.error) : null),
      el("td", { class: "small muted" }, d.source_updated || fmtTime(d.updated_at)),
      el("td", {}, el("button", { class: "ghost small", onclick: () => deleteDoc(d) }, t("delete"))));
  });
  $("#docs").replaceChildren(...(rows.length ? rows : [el("tr", {}, el("td", { colspan: 8, class: "muted" }, t("noDocs")))]));
}

function renderQueries(queries) {
  const rows = queries.map((q) => el("tr", {},
    el("td", { class: "small muted" }, fmtTime(q.created_at)),
    el("td", {}, q.user_name),
    el("td", { class: "q", title: q.answer || "" }, q.question),
    el("td", {}, statusPill(q.status), q.cached ? el("span", { class: "pill" }, t("cached")) : null),
    el("td", { class: "num" }, `${q.latency_ms ?? ""} ms`),
    el("td", { class: "num" }, fmtUsd(q.cost_usd)),
    el("td", {}, q.feedback === 1 ? "👍" : q.feedback === -1 ? "👎" : "", q.feedback_comment ? el("div", { class: "small muted" }, q.feedback_comment) : null)));
  $("#queries").replaceChildren(...(rows.length ? rows : [el("tr", {}, el("td", { colspan: 7, class: "muted" }, t("noQueries")))]));
}

async function deleteDoc(d) {
  if (!confirm(t("confirmDelete", [d.source]))) return;
  try {
    await api(`/v1/admin/documents/${encodeURIComponent(d.id)}`, { method: "DELETE" });
    toast(t("removed"));
    loadAdmin();
  } catch (e) { adminMessage(e.message, true); }
}

async function uploadFiles(files) {
  for (const file of files) {
    adminMessage(t("uploading", [file.name]));
    const form = new FormData();
    form.append("file", file);
    try {
      const data = await (await api("/v1/admin/documents", { method: "POST", form })).json();
      adminMessage(`${data.file}: ${data.status}`);
    } catch (e) { adminMessage(`${file.name}: ${e.message}`, true); }
  }
  loadAdmin();
}

async function runIngest(crawl) {
  const buttons = [$("#sync"), $("#crawl")];
  buttons.forEach((b) => (b.disabled = true));
  try {
    const { job_id } = await (await api("/v1/admin/ingest", { method: "POST", body: { prune: true, crawl } })).json();
    adminMessage(t("running"));
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      const job = await (await api(`/v1/admin/jobs/${job_id}`)).json();
      if (job.status === "running") continue;
      if (job.status === "succeeded") {
        const s = job.stats || {};
        adminMessage((s.crawl ? t("crawled", s.crawl) : "") + t("done", s), s.failed > 0);
      } else adminMessage(t("failed", [job.error]), true);
      break;
    }
    loadAdmin();
    loadServices();
  } catch (e) { adminMessage(e.message, true); }
  finally { buttons.forEach((b) => (b.disabled = false)); }
}

// ------------------------------------------------------------------ wiring
function init() {
  applyLang();
  document.querySelectorAll(".lang-toggle").forEach((b) => b.addEventListener("click", toggleLang));
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter;
    btn.disabled = true;
    try { await signIn($("#api-key").value.trim()); }
    catch (err) { const m = $("#login-error"); m.hidden = false; m.textContent = err.message; }
    finally { btn.disabled = false; }
  });
  $("#logout").addEventListener("click", () => signOut());
  $("#tabs").addEventListener("click", (e) => { if (e.target.dataset.view) switchView(e.target.dataset.view); });

  const q = $("#question");
  const grow = () => { q.style.height = "auto"; q.style.height = `${Math.min(q.scrollHeight, 200)}px`; };
  q.addEventListener("input", grow);
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#ask-form").requestSubmit(); }
  });
  $("#ask-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = q.value.trim();
    if (!text || state.busy) return;
    q.value = "";
    grow();
    ask(text);
  });
  $("#examples").addEventListener("click", (e) => { if (e.target.classList.contains("example")) ask(e.target.textContent); });
  $("#new-chat").addEventListener("click", newChat);
  $("#close-sources").addEventListener("click", () => $("#sources-panel").classList.remove("open"));

  $("#upload").addEventListener("change", (e) => { uploadFiles([...e.target.files]); e.target.value = ""; });
  $("#sync").addEventListener("click", () => runIngest(false));
  $("#crawl").addEventListener("click", () => runIngest(true));
  $("#refresh-queries").addEventListener("click", loadAdmin);
  const dz = $("#dropzone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("over"));
  dz.addEventListener("drop", (e) => { e.preventDefault(); dz.classList.remove("over"); uploadFiles([...e.dataTransfer.files]); });

  if (state.key) signIn(state.key).catch(() => signOut());
  else signOut();
}

document.addEventListener("DOMContentLoaded", init);
