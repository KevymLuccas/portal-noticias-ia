/* Busca no cliente: carrega busca.json (ou assets/busca-dados.js quando aberto via file://). */
(function () {
  var campo = document.getElementById("campo-busca");
  var lista = document.getElementById("busca-resultados");
  var status = document.getElementById("busca-status");
  if (!campo || !lista) return;
  var indice = null;

  function normalizar(s) {
    return (s || "").toString().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  }
  function esc(s) {
    return (s || "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function carregarScript(cb) {
    var s = document.createElement("script");
    s.src = "assets/busca-dados.js";
    s.onload = function () { cb(window.__BUSCA || []); };
    s.onerror = function () { cb([]); };
    document.head.appendChild(s);
  }
  function carregar(cb) {
    if (indice) return cb(indice);
    if (location.protocol === "file:" || !window.fetch) {
      return carregarScript(function (d) { indice = d; cb(d); });
    }
    fetch("busca.json").then(function (r) { return r.json(); })
      .then(function (d) { indice = d; cb(d); })
      .catch(function () { carregarScript(function (d) { indice = d; cb(d); }); });
  }
  function buscar() {
    var q = normalizar(campo.value.trim());
    if (q.length < 2) { lista.innerHTML = ""; status.textContent = "Digite pelo menos 2 letras."; return; }
    var termos = q.split(/\s+/);
    carregar(function (dados) {
      var achados = dados.filter(function (a) {
        var alvo = normalizar([a.t, a.s, a.c, (a.g || []).join(" ")].join(" "));
        return termos.every(function (t) { return alvo.indexOf(t) !== -1; });
      }).slice(0, 50);
      status.textContent = achados.length ? achados.length + " resultado(s)" : "Nenhuma notícia encontrada.";
      lista.innerHTML = achados.map(function (a) {
        return '<article class="linha"><a class="linha-img" href="' + esc(a.u) + '" tabindex="-1" aria-hidden="true">' +
          (a.i ? '<img src="' + esc(a.i) + '" alt="" width="640" height="336" loading="lazy">' : "") +
          '</a><div><span class="selo">' + esc(a.c) + '</span><h3><a href="' + esc(a.u) + '">' + esc(a.t) +
          '</a></h3><p class="meta">' + esc(a.d) + "</p></div></article>";
      }).join("");
    });
  }
  var params = new URLSearchParams(location.search);
  if (params.get("q")) campo.value = params.get("q");
  campo.addEventListener("input", buscar);
  document.querySelector(".busca-grande").addEventListener("submit", function (e) { e.preventDefault(); buscar(); });
  buscar();
})();
