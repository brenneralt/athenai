/* =============================================================================
   AthenAI — microinterações e animações em JavaScript puro.
   --------------------------------------------------------------------------
   Regras deste arquivo:
   - sem dependências externas (HTMX vem de /static/vendor);
   - tudo por delegação de eventos em `document` — nenhum listener é
     registrado duas vezes após uma troca do HTMX;
   - respeita `prefers-reduced-motion`: sem animação quando o sistema pedir;
   - sem JS nada é obrigatório: o conteúdo já está no HTML (progressiva).
   ========================================================================== */
(function () {
  "use strict";

  var reduzido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduzido) document.documentElement.classList.add("no-motion");

  /* --- 1. Navegação lateral (gaveta no mobile) ---------------------------- */
  var sidebar = document.getElementById("sidebar");
  var overlay = document.getElementById("sidebarOverlay");
  var toggle = document.getElementById("sidebarToggle");

  function abrirSidebar() {
    if (!sidebar) return;
    sidebar.classList.add("aberta");
    if (overlay) { overlay.hidden = false; overlay.classList.add("ativo"); }
    if (toggle) toggle.setAttribute("aria-expanded", "true");
  }

  function fecharSidebar() {
    if (!sidebar) return;
    sidebar.classList.remove("aberta");
    if (overlay) { overlay.classList.remove("ativo"); overlay.hidden = true; }
    if (toggle) toggle.setAttribute("aria-expanded", "false");
  }

  if (toggle) {
    toggle.addEventListener("click", function () {
      if (sidebar && sidebar.classList.contains("aberta")) fecharSidebar();
      else abrirSidebar();
    });
  }
  if (overlay) overlay.addEventListener("click", fecharSidebar);

  document.addEventListener("keydown", function (evt) {
    if (evt.key === "Escape" && !document.querySelector('.modal[data-aberto="1"]')) fecharSidebar();
  });

  // fecha a gaveta ao navegar (a troca de página acontece por link comum)
  document.addEventListener("click", function (evt) {
    var alvo = evt.target && evt.target.closest ? evt.target.closest(".nav-item") : null;
    if (alvo && sidebar && sidebar.classList.contains("aberta")) fecharSidebar();
  });

  /* --- 2. Entrada progressiva dos blocos ---------------------------------- */
  function revelar(el) { el.classList.add("visivel"); }

  function observarRevelacao() {
    var blocos = document.querySelectorAll(".revelar:not(.visivel)");
    if (!blocos.length) return;

    if (reduzido || !("IntersectionObserver" in window)) {
      Array.prototype.forEach.call(blocos, revelar);
      return;
    }

    var obs = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (entrada) {
        if (!entrada.isIntersecting) return;
        var el = entrada.target;
        var atraso = parseInt(el.getAttribute("data-atraso") || "0", 10);
        window.setTimeout(function () { revelar(el); }, atraso);
        obs.unobserve(el);
      });
    }, { rootMargin: "0px 0px -40px 0px", threshold: 0.08 });

    Array.prototype.forEach.call(blocos, function (el) { obs.observe(el); });
  }

  /* --- 3. Contadores (valor real, animação só visual) --------------------- */
  function formatar(valor, decimais) {
    try {
      return new Intl.NumberFormat("pt-BR", {
        minimumFractionDigits: decimais,
        maximumFractionDigits: decimais,
      }).format(valor);
    } catch (erro) { /* ambiente sem Intl: mostramos o número cru */
      return decimais ? valor.toFixed(decimais) : String(Math.round(valor));
    }
  }

  function animarContador(el) {
    if (el.dataset.contado === "1") return;
    el.dataset.contado = "1";

    var alvo = parseFloat(el.getAttribute("data-contar"));
    var decimais = parseInt(el.getAttribute("data-decimais") || "0", 10);
    if (isNaN(alvo)) return;

    if (reduzido) { el.textContent = formatar(alvo, decimais); return; }

    var duracao = 700;
    var inicio = null;
    function passo(agora) {
      if (inicio === null) inicio = agora;
      var t = Math.min(1, (agora - inicio) / duracao);
      var suave = 1 - Math.pow(1 - t, 3); // ease-out cúbico
      el.textContent = formatar(alvo * suave, decimais);
      if (t < 1) window.requestAnimationFrame(passo);
      else el.textContent = formatar(alvo, decimais);
    }
    window.requestAnimationFrame(passo);
  }

  function ativarMetricas(raiz) {
    var escopo = raiz || document;
    var contadores = escopo.querySelectorAll("[data-contar]");
    Array.prototype.forEach.call(contadores, animarContador);

    var barras = escopo.querySelectorAll("[data-progresso]");
    Array.prototype.forEach.call(barras, function (barra) {
      var pct = parseFloat(barra.getAttribute("data-progresso"));
      if (isNaN(pct)) return;
      var largura = Math.max(0, Math.min(100, pct)) + "%";
      if (reduzido) { barra.style.width = largura; return; }
      // parte do zero e cresce até o valor real (o HTML já traz o valor final
      // para o caso de a página ser lida sem JavaScript)
      barra.style.width = "0%";
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(function () { barra.style.width = largura; });
      });
    });

    var aneis = escopo.querySelectorAll("[data-anel]");
    Array.prototype.forEach.call(aneis, function (anel) {
      var pct = parseFloat(anel.getAttribute("data-anel"));
      if (isNaN(pct)) return;
      var circ = 2 * Math.PI * 32; // r = 32 no SVG (74px)
      anel.style.strokeDasharray = String(circ);
      anel.style.strokeDashoffset = String(circ * (1 - Math.max(0, Math.min(100, pct)) / 100));
    });
  }

  /* --- 4. Estados de botão durante requisições do HTMX -------------------- */
  function botaoDe(el) {
    if (!el) return null;
    if (el.tagName === "BUTTON" || el.classList.contains("btn")) return el;
    return el.closest ? el.closest("button, .btn") : null;
  }

  document.addEventListener("htmx:beforeRequest", function (evt) {
    var btn = botaoDe(evt.detail && evt.detail.elt);
    if (btn) {
      btn.classList.add("is-loading");
      btn.setAttribute("aria-busy", "true");
      btn.disabled = true;
    }

    // histórico real da conversa (estado vive no DOM, o servidor é sem estado)
    var form = document.getElementById("formPergunta");
    var campoHistorico = document.getElementById("historico");
    var thread = document.getElementById("thread");
    if (form && campoHistorico && thread) {
      var itens = [];
      var baloes = thread.querySelectorAll(".msg");
      for (var i = Math.max(0, baloes.length - 12); i < baloes.length; i++) {
        var balao = baloes[i];
        var corpo = balao.querySelector(".msg-corpo");
        if (!corpo) continue;
        itens.push({
          papel: balao.classList.contains("msg-aluno") ? "aluno" : "professor",
          texto: corpo.textContent.trim(),
        });
      }
      campoHistorico.value = JSON.stringify(itens);
    }

    var digitando = document.querySelector(".digitando");
    if (digitando) digitando.classList.add("ativo");
    if (thread) thread.scrollTop = thread.scrollHeight;
  });

  document.addEventListener("htmx:afterRequest", function (evt) {
    var btn = botaoDe(evt.detail && evt.detail.elt);
    if (btn) {
      btn.classList.remove("is-loading");
      btn.removeAttribute("aria-busy");
      btn.disabled = false;
    }
    var digitando = document.querySelector(".digitando");
    if (digitando) digitando.classList.remove("ativo");
  });

  /* Falha de requisição → aviso visível no topo do conteúdo (R1, C1).
     O detalhe técnico (status + corpo) vai só para o console: o usuário vê
     linguagem de uso, não jargão nem traceback. */
  function mostrarAvisoHtmx(mensagem) {
    var regiao = document.getElementById("avisoHtmx");
    if (!regiao) return;
    regiao.textContent = mensagem;
    regiao.hidden = false;
    window.clearTimeout(mostrarAvisoHtmx._ocultar);
    mostrarAvisoHtmx._ocultar = window.setTimeout(function () {
      regiao.hidden = true;
      regiao.textContent = "";
    }, 9000);
  }

  function mensagemDeFalha(xhr) {
    var status = xhr ? xhr.status : 0;
    if (status === 422) {
      return "Formulário incompleto ou inválido — confira os campos obrigatórios e tente novamente.";
    }
    if (status === 404) {
      return "Endereço não encontrado (404). Recarregue a página e tente de novo.";
    }
    if (status === 500) {
      return "Erro interno ao executar a operação — tente novamente. Detalhe técnico no console do navegador.";
    }
    if (!status) {
      return "Falha de conexão com o servidor local — verifique se o AthenAI está rodando.";
    }
    return "A operação falhou (HTTP " + status + "). Tente novamente.";
  }

  document.addEventListener("htmx:responseError", function (evt) {
    var digitando = document.querySelector(".digitando");
    if (digitando) digitando.classList.remove("ativo");
    var xhr = evt.detail && evt.detail.xhr;
    if (xhr) {
      console.error(
        "[athenai] requisição falhou:", xhr.status,
        (xhr.responseText || "").slice(0, 500)
      );
    }
    mostrarAvisoHtmx(mensagemDeFalha(xhr));
  });

  document.addEventListener("htmx:sendError", function () {
    var digitando = document.querySelector(".digitando");
    if (digitando) digitando.classList.remove("ativo");
    mostrarAvisoHtmx(mensagemDeFalha(null));
  });

  /* --- 5. Trocas do HTMX (chat, resultados) ------------------------------- */
  document.addEventListener("htmx:afterSwap", function (evt) {
    var alvo = evt.detail && evt.detail.target;

    // rola a conversa para a mensagem nova
    var thread = document.getElementById("thread");
    if (thread && alvo && (alvo.id === "thread" || thread.contains(alvo))) {
      thread.scrollTop = thread.scrollHeight;
      // com a primeira pergunta enviada, a apresentação some
      var vazio = thread.querySelector(".chat-vazio");
      if (vazio && thread.querySelector(".msg")) vazio.parentNode.removeChild(vazio);
    }

    // o que acabou de chegar entra com o mesmo tratamento do resto da página
    if (alvo) ativarMetricas(alvo);
    observarRevelacao();

    // resultado de comando: destaque breve (feedback visual real)
    var saida = alvo && alvo.querySelector ? alvo.querySelector(".saida-status") : null;
    if (saida && !reduzido) {
      saida.classList.add("pulso-ok");
      window.setTimeout(function () { saida.classList.remove("pulso-ok"); }, 700);
    }

    // formulário de conversa: limpa o campo depois de enviar
    var form = document.getElementById("formPergunta");
    if (form && alvo && alvo.id === "thread") {
      var area = form.querySelector("textarea[name='pergunta']");
      if (area) { area.value = ""; area.style.height = "auto"; }
    }
  });

  /* --- 6. Sugestões do Professor (interação real) ------------------------- */
  document.addEventListener("click", function (evt) {
    var btn = evt.target && evt.target.closest ? evt.target.closest("[data-pergunta]") : null;
    if (!btn) return;
    var form = document.getElementById("formPergunta");
    if (!form) return;
    var area = form.querySelector("textarea[name='pergunta']");
    if (!area) return;
    evt.preventDefault();
    area.value = btn.getAttribute("data-pergunta");
    area.focus();
    if (typeof form.requestSubmit === "function") form.requestSubmit();
    else form.submit();
  });

  /* --- 7. Composer: tamanho automático e Enter envia ---------------------- */
  document.addEventListener("input", function (evt) {
    var area = evt.target;
    if (!area || area.tagName !== "TEXTAREA" || area.name !== "pergunta") return;
    area.style.height = "auto";
    area.style.height = Math.min(190, area.scrollHeight) + "px";
  });

  document.addEventListener("keydown", function (evt) {
    var area = evt.target;
    if (!area || area.tagName !== "TEXTAREA" || area.name !== "pergunta") return;
    if (evt.key === "Enter" && !evt.shiftKey) {
      evt.preventDefault();
      var form = area.closest("form");
      if (form && typeof form.requestSubmit === "function") form.requestSubmit();
    }
  });

  /* --- 7. Modal (sem biblioteca: CSS do Bootstrap + este código) ---------- */
  function backdropDe(modal) {
    var bd = document.createElement("div");
    bd.className = "modal-backdrop fade show";
    document.body.appendChild(bd);
    return bd;
  }

  function abrirModal(seletor) {
    var modal = typeof seletor === "string" ? document.querySelector(seletor) : seletor;
    if (!modal || modal.dataset.aberto === "1") return;
    modal.dataset.aberto = "1";
    modal.style.display = "block";
    modal.classList.add("show");
    modal.removeAttribute("aria-hidden");
    modal._backdrop = backdropDe(modal);
    document.body.style.overflow = "hidden";
    var foco = modal.querySelector("input, select, textarea, button");
    if (foco) foco.focus();
  }

  function fecharModal(modal) {
    if (!modal || modal.dataset.aberto !== "1") return;
    modal.dataset.aberto = "0";
    modal.style.display = "none";
    modal.classList.remove("show");
    modal.setAttribute("aria-hidden", "true");
    if (modal._backdrop) {
      modal._backdrop.parentNode.removeChild(modal._backdrop);
      modal._backdrop = null;
    }
    document.body.style.overflow = "";
  }

  document.addEventListener("click", function (evt) {
    var alvo = evt.target && evt.target.closest ? evt.target : null;
    if (!alvo) return;

    var abrir = alvo.closest("[data-abrir-modal]");
    if (abrir) {
      evt.preventDefault();
      abrirModal(abrir.getAttribute("data-abrir-modal"));
      return;
    }

    var fechar = alvo.closest("[data-fechar-modal], [data-bs-dismiss='modal']");
    if (fechar) {
      evt.preventDefault();
      fecharModal(fechar.closest(".modal"));
      return;
    }

    // clique fora do diálogo (no próprio fundo) fecha
    if (alvo.classList && alvo.classList.contains("modal")) fecharModal(alvo);
  });

  document.addEventListener("keydown", function (evt) {
    if (evt.key !== "Escape") return;
    var aberto = document.querySelector('.modal[data-aberto="1"]');
    if (aberto) { fecharModal(aberto); return; }
    fecharSidebar();
  });

  /* --- 8. Liga a página --------------------------------------------------- */
  function iniciar() {
    observarRevelacao();
    ativarMetricas(document);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }

  // conteúdo injetado por HTMX sem `htmx:afterSwap` (casos de innerHTML puro)
  document.addEventListener("htmx:load", iniciar);
})();
