// Status page for one request: shows progress, then the results, without leaving the website.
(function () {
  var REPO = "sahiljangra12/replicaudit";
  var $ = function (id) { return document.getElementById(id); };
  function esc(s) { var d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; }
  // [label, tone]; the same words as on the audit page (replicaudit/verdicts.py)
  var VERD = /*VERDICTS*/{};
  var MARK = { good: "✓", mixed: "?", bad: "≠", none: "–" };
  var METHOD = { authors_code: "Authors' own code", ai_rebuild: "AI reconstruction", shipped_output: "Output supplied by the authors" };
  var timer;

  function step(id, state, text) {
    var el = $(id); el.className = "st " + state;
    if (text) el.querySelector(".st-s").textContent = text;
  }
  function fmt(x) { x = x == null ? NaN : Number(x); return isNaN(x) ? "—" : x && Math.abs(x) < 1e-4 ? x.toPrecision(3) : x.toFixed(4); }

  // ---------- progress bar ----------
  // The percentage comes only from steps that GitHub Actions reports as finished. The long step that runs the
  // code does not report from inside, so the bar waits there and the elapsed time is shown instead.
  function setProgress(pct, label, note, mode) {
    pct = Math.max(0, Math.min(100, Math.round(pct)));
    var bar = $("pbar"); if (!bar) return;
    bar.className = "card pbar" + (mode ? " " + mode : "");
    $("p-fill").style.width = pct + "%";
    $("p-pct").textContent = pct + "%";
    $("p-track").setAttribute("aria-valuenow", pct);
    if (label) $("p-label").textContent = label;
    $("p-note").textContent = note || "";
  }
  var shown = 0; // never move backwards
  function moveTo(pct, label, note) { shown = Math.max(shown, pct); setProgress(shown, label, note, "live"); }

  function stepsDone(job) {
    var st = job.steps || [], n = st.length || 1, d = 0;
    st.forEach(function (x) { if (x.status === "completed") d++; else if (x.status === "in_progress") d += 0.5; });
    return d / n;
  }
  function mins(a, b) { return Math.max(0, ((b ? new Date(b) : new Date()) - new Date(a)) / 60000); }

  function fromJobs(jobs) {
    var byName = {}; jobs.forEach(function (j) { byName[j.name] = j; });
    var f = byName.fetch, a = byName.audit, p = byName.publish;
    if (p && p.status !== "queued") {
      return [90 + 9 * stepsDone(p), "Publishing the results, charts and report…", p.status === "completed"];
    }
    if (a && a.status !== "queued" && !(f && f.status !== "completed")) {   // both jobs start together
      var st = a.steps || [], run = null, before = 0, total = 0;
      st.forEach(function (x) { if (/run the audit/i.test(x.name)) run = x; });
      if (run && run.status === "completed") return [89, "Audit finished; saving the results…", false];
      if (run && run.status === "in_progress") {
        var t = mins(run.started_at);
        return [50, "Running the code and comparing the numbers…",
                false, "Running for " + Math.max(1, Math.round(t)) + " min. This step takes at most 12 minutes and does not report from inside."];
      }
      st.forEach(function (x) { if (run && x.number >= run.number) return; total++; if (x.status === "completed") before++; });
      return [25 + 25 * (total ? before / total : 0), "Preparing the computer: installing R, Python and the free model (≤ 5 min)…", false];
    }
    if (f && f.status !== "queued") return [10 + 15 * stepsDone(f), "Downloading the paper, data and code, and checking there is enough to audit…", false];
    return [10, "Waiting in line.", false];
  }

  // What each stage does, tied to the job or step that really does it.
  function stages(jobs, state) {
    var by = {}; (jobs || []).forEach(function (j) { by[j.name] = j; });
    function job(n) { var j = by[n]; return !j || j.status === "queued" ? "todo" : j.status === "completed" ? (j.conclusion === "success" ? "done" : j.conclusion === "skipped" ? "todo" : "bad") : "now"; }
    function run() { var x = null; ((by.audit || {}).steps || []).forEach(function (s) { if (/run the audit/i.test(s.name)) x = s; }); return x; }
    var r = run(), rs = !r || r.status === "queued" || r.status === "pending" ? "todo" : r.status === "completed" ? (r.conclusion === "success" ? "done" : r.conclusion === "skipped" ? "todo" : "bad") : "now";
    var prep = rs !== "todo" ? "done" : job("fetch") === "done" && job("audit") === "now" ? "now" : "todo";
    var list = [["done", "Request and materials received"], [job("fetch"), "Downloading, unpacking and checking the files"],
      [prep, "Installing the software the code needs"], [rs, "Reading the estimates, running the original code, matching results, then reconstruction and sensitivity checks where they apply"],
      [job("publish"), "Saving the evidence and the report"], [state === "done" ? "now" : "todo", "Waiting for a person to review it"]];
    var words = { done: ["✓", "done"], now: ["●", "in progress"], todo: ["○", "not started"], bad: ["!", "stopped"] };
    $("stages").innerHTML = list.map(function (x) { return '<li class="' + x[0] + '"><b aria-hidden="true">' + words[x[0]][0] + "</b><span>" + x[1] + '<span class="vh">, ' + words[x[0]][1] + "</span></span></li>"; }).join("");
  }

  var runId = null;
  function busy(e, again) {
    $("t-err").textContent = /rate limit|403/i.test(e.message)
      ? "Live updates are paused for a few minutes (GitHub's limit for visitors). The audit itself keeps running."
      : e.message;
    timer = setTimeout(again, /rate limit|403/i.test(e.message) ? 300000 : 120000);
  }
  function gh(path) {
    return fetch("https://api.github.com/repos/" + REPO + path).then(function (res) {
      if (res.status === 404) throw new Error("No request with this number.");
      if (!res.ok) throw new Error(res.status === 403 ? "rate limit" : "The status service is busy. It will retry shortly.");
      return res.json();
    });
  }

  function load(r) {
    clearTimeout(timer);
    $("ask").hidden = true; $("track").hidden = false;
    gh("/issues/" + r).then(function (iss) {
      $("t-err").textContent = "";
      var labels = (iss.labels || []).map(function (l) { return l.name; });
      $("t-title").textContent = (iss.title || "").replace(/^\[Audit\]\s*/, "");
      $("t-meta").textContent = "Request #" + r + " · received " + new Date(iss.created_at).toLocaleString();
      step("s1", "done", "We have your request and materials.");
      var done = labels.indexOf("results-ready") >= 0, failed = labels.indexOf("audit-failed") >= 0;
      stages(null, done ? "done" : "");
      if (done) $("stages").innerHTML = $("stages").innerHTML.replace(/class="todo"><b aria-hidden="true">○/g, 'class="done"><b aria-hidden="true">✓').replace(/not started/g, "done");
      if (failed) $("stages").innerHTML = "";
      if (failed) { setProgress(100, "Stopped: see the reason below.", "", "bad"); step("s2", "done"); step("s3", "bad", "The audit couldn't be completed. The details are below."); return showResults(iss); }
      if (done) { setProgress(100, "Done. Results are below.", "", "ok"); step("s2", "done", "Finished."); step("s3", "done", "Results are below."); return showResults(iss); }
      step("s2", "now", "Running the authors' code and checking every number. The whole audit takes about 10–15 minutes."); step("s3", "todo");
      moveTo(8, "Request received. Starting the audit…");
      track(r);
    }).catch(function (e) { busy(e, function () { load(r); }); });
  }

  // One GitHub call per refresh while the audit runs (visitors may make 60 an hour).
  function track(r) {
    clearTimeout(timer);
    var findRun = runId ? Promise.resolve(runId) :
      gh("/actions/workflows/audit.yml/runs?per_page=40").then(function (j) {
        var hit = (j.workflow_runs || []).filter(function (w) { return w.display_title === "Audit request #" + r; })[0];
        if (hit) runId = hit.id;
        return runId;
      });
    findRun.then(function (id) {
      if (!id) { moveTo(8, "Request received. Starting the audit…", "The audit starts within a few minutes."); timer = setTimeout(function () { track(r); }, 75000); return; }
      return gh("/actions/runs/" + id + "/jobs").then(function (j) {
        $("t-err").textContent = "";
        var jobs = j.jobs || [];
        var allDone = jobs.length && jobs.every(function (x) { return x.status === "completed"; });
        var failedJob = jobs.some(function (x) { return x.conclusion === "failure" || x.conclusion === "cancelled"; });
        if (allDone || failedJob) { timer = setTimeout(function () { load(r); }, 15000); moveTo(99, "Finishing up…"); return; }
        stages(jobs);
        var x = fromJobs(jobs);
        moveTo(x[0], x[1], x[3] || "Updates every minute or so. You can close this page and come back later.");
        timer = setTimeout(function () { track(r); }, 75000);
      });
    }).catch(function (e) { busy(e, function () { track(r); }); });
  }

  function showResults(iss) {
    return fetch(iss.comments_url).then(function (r) { return r.json(); }).then(function (cs) {
      var slug = null;
      (cs || []).forEach(function (c) { var m = /slug:([a-z0-9-]+)/.exec(c.body || ""); if (m) slug = m[1]; });
      if (!slug) { $("results").innerHTML = '<p class="sub">Results are being published. Refresh in a minute.</p>'; return; }
      var raw = "https://raw.githubusercontent.com/" + REPO + "/main/audits/" + slug + "/";
      return Promise.all([fetch(raw + "submission.json").then(function (r) { return r.json(); }),
                          fetch(raw + "audit.json").then(function (r) { return r.ok ? r.json() : null; })])
        .then(function (x) { render(x[0], x[1], slug); });
    }).catch(function () { $("results").innerHTML = '<p class="sub">Results are being published. Refresh in a minute.</p>'; });
  }

  function render(sub, au, slug) {
    var h = [];
    if (sub.status === "not enough material" || sub.status === "could not fetch" || sub.status === "needs estimates" || !au) {
      var head = { "not enough material": "Not enough material to run this audit.",
                   "could not fetch": "The materials could not be downloaded.",
                   "needs estimates": "No estimates to check." }[sub.status] || "The audit could not be completed.";
      h.push('<div class="note red-note" role="alert"><b>' + head + '</b> ' + esc(sub.error || "") +
             '<div style="margin-top:12px"><a class="btn" href="submit.html">Send it again with the missing files</a></div></div>');
      $("results").innerHTML = h.join(""); return;
    }
    if ((au.authors_code || {}).time_limit_reached) h.push('<div class="note amber" style="margin-bottom:12px">The authors\' code was stopped at the 5-minute limit, so some of its results may be missing. Estimates it didn\'t reach are marked.</div>');
    if (au.time_limit_reached) h.push('<div class="note amber" style="margin-bottom:12px">The AI stage reached its 5-minute limit, so some estimates or robustness checks were not attempted.</div>');
    (sub.notes_material || []).forEach(function (t) { h.push('<div class="note amber" style="margin-bottom:12px">' + esc(t) + "</div>"); });
    var cl = au.claims || [], T = { good: 0, mixed: 0, bad: 0, none: 0 };
    cl.forEach(function (c) { T[(VERD[(c.compare || {}).verdict] || VERD.pending)[1]]++; });
    var ac = au.authors_code || {};
    h.push('<div class="note amber"><b>Automated result, not yet reviewed.</b> A person checks every audit before it is published with its full report.</div>');
    if (au.ai_withheld) h.push('<div class="note amber">' + esc(au.ai_withheld) + "</div>");
    h.push('<div class="grid g4 tiles" style="margin:20px 0">' + [["good", "green", "reproduced"], ["bad", "red", "differ from the paper"], ["mixed", "", "need a person's decision"], ["none", "", "could not be checked"]].map(function (k) {
      return '<div class="card stat"><div class="num ' + (T[k[0]] ? k[1] : "") + '">' + T[k[0]] + '</div><div class="lbl">' + k[2] + "</div></div>"; }).join("") + "</div>");
    h.push('<p class="small">' + cl.length + " estimates. The authors' " + esc(ac.language || "") + " code " + esc({ ran: "ran without errors", "ran with errors": "stopped with an error in at least one script", "needs translation": "is Stata, which this server cannot run", "no code": "was not found" }[ac.status] || ac.status || "was not run") +
      ". " + (au.ai_scripts_ran ? "An AI model also rebuilt part of the analysis" + (au.model ? " (" + esc(au.model) + ")" : "") + "." : "No finding here rests on AI.") + "</p>");
    if (ac.reason) h.push('<div class="note amber">' + esc(ac.reason) + "</div>");
    if (au.problem) h.push('<div class="note amber">' + esc(au.problem) + "</div>");
    h.push('<div class="table" tabindex="0" role="region" aria-label="Estimates"><table class="est est5"><thead><tr><th scope="col">ID</th><th scope="col">Estimate</th><th scope="col" class="n">Paper</th><th scope="col" class="n">Computed</th><th scope="col">Finding</th></tr></thead><tbody>');
    cl.forEach(function (c) {
      var rb = c.rebuilt || {}, cm = c.compare || {}, v = VERD[cm.verdict] || VERD.pending, x = cm.explanation || {};
      h.push("<tr><td class='mono'>" + esc(c.id) + "</td><td class='desc'>" + esc(c.description) + (c.main ? ' <span class="pill t-info" style="padding:2px 8px;font-size:11px">Headline</span>' : "") +
        "</td><td class='n' data-l='Paper'>" + esc(c.b) + (c.se ? "<div class='sub'>(" + esc(c.se) + ")</div>" : "") + "</td><td class='n' data-l='Computed'>" + (rb.b != null ? fmt(rb.b) + "<div class='sub'>(" + fmt(rb.se) + ")</div>" : "—") +
        "</td><td><span class='pill t-" + v[1] + "'><i aria-hidden='true'>" + MARK[v[1]] + "</i>" + esc(v[0]) + "</span><div class='sub'>" + esc(METHOD[cm.method] || "") + (x.differs && v[1] !== "good" ? "<br>" + esc(x.differs) : "") + "</div></td></tr>");
    });
    h.push("</tbody></table></div>");
    h.push('<div class="btns"><a class="btn" href="audits/' + esc(slug) + '/index.html">Open the full audit with its evidence</a></div>' +
      '<p class="tiny" style="margin-top:10px">The full page appears a minute or two after the results.</p>');
    $("results").innerHTML = h.join("");
  }

  // A request sent from the website first waits in the intake queue (code like 3fa9c01b5e2d4a77);
  // GitHub picks it up (its schedule can lag by hours) and gives it a request number.
  function loadQueued(q) {
    clearTimeout(timer);
    $("ask").hidden = true; $("track").hidden = false;
    var API = document.body.getAttribute("data-api") || "https://replicaudit-intake.netlify.app";
    fetch(API + "/api/status?id=" + q)
      .then(function (res) { return res.json().then(function (j) { if (!res.ok) throw new Error(j.error || "The status service is busy. It will retry shortly."); return j; }); })
      .then(function (j) {
        if (j.issue) {
          try { localStorage.setItem("ra-last-request", String(j.issue)); } catch (e) {}
          history.replaceState(null, "", "?r=" + j.issue); return load(String(j.issue));
        }
        $("t-title").textContent = (j.title || "").replace(/^\[Audit\]\s*/, "");
        $("t-meta").textContent = "Request code " + q + " · received " + new Date(j.created).toLocaleString();
        step("s1", "done", "We have your request and materials.");
        step("s2", "now", "Waiting to be picked up.");
        moveTo(4, "Received. Waiting to be picked up…", "GitHub usually picks requests up within a few hours, sometimes sooner. You can close this page and come back.");
        step("s3", "todo");
        timer = setTimeout(function () { loadQueued(q); }, 60000);
      })
      .catch(function (e) { $("t-err").textContent = e.message; timer = setTimeout(function () { loadQueued(q); }, 120000); });
  }
  function open(v) {
    v = (v || "").trim();
    if (/^[a-f0-9]{16}$/i.test(v)) { history.replaceState(null, "", "?q=" + v.toLowerCase()); return loadQueued(v.toLowerCase()); }
    v = v.replace(/\D/g, "");
    if (v) { history.replaceState(null, "", "?r=" + v); return load(v); }
    $("ask").hidden = false; $("track").hidden = true;
  }

  document.addEventListener("DOMContentLoaded", function () {
    var p = new URLSearchParams(location.search), r = p.get("q") || p.get("r");
    if (!r) { try { r = localStorage.getItem("ra-last-request"); } catch (e) {} }
    $("go-track").addEventListener("click", function () { open($("rnum").value); });
    open(r);
  });
})();
