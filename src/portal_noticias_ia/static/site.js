/* Tema claro/escuro e botão "copiar link". */
(function () {
  var raiz = document.documentElement;
  var botao = document.querySelector(".tema-btn");
  if (botao) {
    botao.addEventListener("click", function () {
      var atual = raiz.getAttribute("data-tema") || "claro";  /* o padrão é o papel claro */
      var novo = atual === "escuro" ? "claro" : "escuro";
      raiz.setAttribute("data-tema", novo);
      try { localStorage.setItem("tema", novo); } catch (e) {}
    });
  }
  document.querySelectorAll(".copiar").forEach(function (b) {
    b.addEventListener("click", function () {
      var url = b.getAttribute("data-url");
      if (navigator.clipboard) {
        navigator.clipboard.writeText(url).then(function () { b.textContent = "Link copiado"; });
      } else {
        window.prompt("Copie o link:", url);
      }
    });
  });
})();
