(function () {
  var root = document.documentElement;
  function stored() { try { return localStorage.getItem("ra-theme"); } catch (e) { return null; } }
  var t = stored() || (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  root.setAttribute("data-theme", t);
  root.classList.add("js");

  document.addEventListener("DOMContentLoaded", function () {
    var b = document.getElementById("theme");
    if (b) b.addEventListener("click", function () {
      var n = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", n);
      try { localStorage.setItem("ra-theme", n); } catch (e) {}
    });
    var m = document.getElementById("menu"), links = document.querySelector(".nav-links");
    if (m && links) m.addEventListener("click", function () {
      var open = links.classList.toggle("open"); m.setAttribute("aria-expanded", open);
    });
    if (m && links) document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && links.classList.contains("open")) { links.classList.remove("open"); m.setAttribute("aria-expanded", false); m.focus(); }
    });

    // evidence rows
    document.querySelectorAll(".ev-btn").forEach(function (b) {
      var row = document.getElementById(b.getAttribute("aria-controls"));
      b.addEventListener("click", function () {
        var on = row.classList.toggle("open");
        b.setAttribute("aria-expanded", on);
        b.firstChild.textContent = on ? "Hide evidence" : "Show evidence";
      });
    });

    // save a chart as an SVG file: vector, so it prints at any resolution
    document.querySelectorAll(".chart svg").forEach(function (svg) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "chart-dl"; b.textContent = "Save chart (SVG)";
      b.addEventListener("click", function () {
        var c = svg.cloneNode(true), from = svg.querySelectorAll("*"), to = c.querySelectorAll("*");
        from.forEach(function (e, i) {
          var cs = getComputedStyle(e);
          ["fill", "stroke", "font-family", "opacity"].forEach(function (k) { to[i].style.setProperty(k, cs.getPropertyValue(k)); });
        });
        c.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        c.style.background = getComputedStyle(svg.closest(".chart")).backgroundColor;
        var a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(c)], { type: "image/svg+xml" }));
        a.download = "replicaudit-chart.svg"; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
      });
      svg.closest(".chart").appendChild(b);
    });

    // scroll reveal
    var els = document.querySelectorAll(".reveal");
    els.forEach(function (e) { if (e.getBoundingClientRect().top < window.innerHeight) e.classList.add("in"); });
    setTimeout(function () { els.forEach(function (e) { e.classList.add("in"); }); }, 2500); // never leave content hidden
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (es) {
        es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
      }, { threshold: 0.12 });
      els.forEach(function (e) { io.observe(e); });
    } else { els.forEach(function (e) { e.classList.add("in"); }); }

    // registry filter
    var q = document.getElementById("q"), fs = document.querySelectorAll("[data-filter]"),
        rows = document.querySelectorAll("[data-text]"), none = document.getElementById("nomatch");
    function filter() {
      var s = (q && q.value || "").toLowerCase(), shown = 0;
      rows.forEach(function (r) {
        var ok = r.getAttribute("data-text").indexOf(s) >= 0;
        fs.forEach(function (f) { if (f.value && (r.getAttribute("data-" + f.getAttribute("data-filter")) || "").split("|").indexOf(f.value) < 0) ok = false; });
        r.style.display = ok ? "" : "none"; if (ok) shown++;
      });
      if (none) none.style.display = shown || !rows.length ? "none" : "";
    }
    if (q && rows.length) q.addEventListener("input", filter);
    fs.forEach(function (f) { f.addEventListener("change", filter); });

    // copy buttons
    document.querySelectorAll("[data-copy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var el = document.getElementById(btn.getAttribute("data-copy"));
        if (!el || !navigator.clipboard) return;
        navigator.clipboard.writeText(el.textContent).then(function () {
          var o = btn.textContent; btn.textContent = "Copied"; setTimeout(function () { btn.textContent = o; }, 1500);
        });
      });
    });
  });
})();
