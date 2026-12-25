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
      // Tenta extrair o nome do campo do response (FastAPI: detail=[{"loc":["body","campo"],"msg":"...",...}])
      var detalhe = "";
      var campo = "";
      var rotulo = "";
      if (xhr && xhr.responseText) {
        try {
          var resp = JSON.parse(xhr.responseText);
          if (resp && resp.detail && Array.isArray(resp.detail) && resp.detail.length > 0) {
            var err = resp.detail[0];
            if (err.loc && Array.isArray(err.loc) && err.loc.length >= 2) {
              // loc = ["body", "nome_do_campo"]
              campo = err.loc[1];
            }
            detalhe = err.msg || "";
          }
        } catch (e) {
          // response não é JSON válido — ignora
        }
      }
      // Mapeia nome do campo para rótulo legível
      var rotulos = {
        "edital_chave": "Edital (chave)",
        "versao": "Versão",
        "cargo": "Cargo",
        "disciplina": "Disciplina",
        "assunto": "Assunto",
        "pergunta": "Pergunta",
        "resposta": "Resposta",
        "questao_id": "Questão",
        "attempt_id": "Tentativa",
        "causa": "Causa",
        "origem": "Origem",
        "arquivo": "Arquivo",
        "banca": "Banca",
        "ano": "Ano",
        "orgao": "Órgão",
        "query": "Busca",
        "top_k": "Top-K",
        "oportunidade": "Oportunidade",
        "edital": "Edital",
        "nome": "Nome",
        "qtd": "Quantidade",
        "seed": "Seed",
        "duracao": "Duração",
        "resultado": "Resultado",
        "motivo": "Motivo",
        "tipo": "Tipo",
        "tipo_desafio": "Tipo de desafio",
        "professor_id": "Professor",
        "fontes_json": "Fontes",
        "historico": "Histórico",
        "confianca": "Confiança",
        "tempo": "Tempo",
        "assistencia": "Assistência",
        "limite": "Limite",
        "qualidade": "Qualidade",
        "registrar": "Registrar",
        "listar": "Listar",
        "exportar": "Exportar",
        "fracos": "Fracos",
        "perfil": "Perfil",
        "dominios": "Domínios",
        "processos": "Processos",
        "bloquear_chrome": "Bloquear Chrome",
        "bloquear_firefox": "Bloquear Firefox",
        "estado": "Estado",
        "id": "ID",
      };
      rotulo = rotulos[campo] || campo;
      if (campo) {
        // Marca o campo como inválido e foca nele
        var input = document.querySelector(
          '[name="' + campo + '"], ' +
          '[id="' + campo + '"]'
        );
        if (input) {
          input.setAttribute("aria-invalid", "true");
          input.classList.add("is-invalid");
          // Foca o campo após um pequeno delay para garantir que o DOM está pronto
          setTimeout(function () { input.focus(); }, 50);
          // Remove a marcação quando o usuário interage
          input.addEventListener("input", function limparInvalido() {
            input.removeAttribute("aria-invalid");
            input.classList.remove("is-invalid");
            input.removeEventListener("input", limparInvalido);
          });
          input.addEventListener("change", function limparInvalido() {
            input.removeAttribute("aria-invalid");
            input.classList.remove("is-invalid");
            input.removeEventListener("change", limparInvalido);
          });
        }
        return "Falta preencher: " + rotulo + " — " + (detalhe || "campo obrigatório");
      }
      return "Formulário incompleto ou inválido — confira os campos obrigatórios e tente novamente.";
    }
    if (status === 404) {
      return "Endereço não encontrado. Recarregue a página e tente de novo.";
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
    // conteúdo novo (troca HTMX) também recupera rascunhos salvos
    if (alvo) restaurarRascunhos(alvo);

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

  /* --- 8. Deletar questão: botão só habilita com alvo escolhido ----------
     A confirmação real (mostrar o que será apagado) é do `hx-confirm` do
     botão; aqui só controlamos habilitação e o texto nomeando a questão
     (ADR-013 P0-2 — nada de "Confirmar (não perguntar)" pré-marcado). */
  document.addEventListener("change", function (evt) {
    var sel = evt.target;
    if (!sel || sel.id !== "del-qid") return;
    var botao = document.getElementById("del-botao");
    if (!botao) return;
    var opcao = sel.options[sel.selectedIndex];
    var rotulo = opcao && sel.value ? opcao.textContent.trim() : "";
    botao.disabled = !rotulo;
    botao.setAttribute(
      "hx-confirm",
      rotulo
        ? 'Apagar a questão "' + rotulo + '"? Isso remove também tentativas, ' +
          "erros e revisões dela — não pode ser desfeito."
        : "Selecione uma questão primeiro."
    );
  });

  /* --- 9. Rascunhos de formulário (ADR-013 P0-2) --------------------------
     Campos com `data-rascunho="chave"` preservam o valor digitado em
     localStorage: recarregar, voltar ou falhar não apaga o que o usuário
     escreveu (A3-RECUPERACAO-01). File inputs não são restauráveis
     (limitação do navegador). O rascunho é limpo só quando o envio
     termina com sucesso. */
  var PREFIXO_RASCUNHO = "athenai:rascunho:";

  function lerRascunho(chave) {
    try { return localStorage.getItem(PREFIXO_RASCUNHO + chave); } catch (e) { return null; }
  }
  function gravarRascunho(chave, valor) {
    try { localStorage.setItem(PREFIXO_RASCUNHO + chave, valor); } catch (e) { /* cota/privado */ }
  }
  function apagarRascunho(chave) {
    try { localStorage.removeItem(PREFIXO_RASCUNHO + chave); } catch (e) { /* ok */ }
  }

  document.addEventListener("submit", function (evt) {
    // Formulário comum (não HTMX): marca o envio como pendente. O rascunho
    // só morre se a página voltar SEM erro de validação do servidor — se
    // voltar com erro, o texto digitado é preservado (A3-TRILHAS-01).
    var form = evt.target;
    if (!form || !form.querySelectorAll) return;
    var campos = form.querySelectorAll("[data-rascunho]");
    var chaves = [];
    for (var i = 0; i < campos.length; i++) {
      if (campos[i].type === "file") continue;
      chaves.push(campos[i].dataset.rascunho);
    }
    if (!chaves.length) return;
    try { sessionStorage.setItem("athenai:rascunho:pendente", JSON.stringify(chaves)); }
    catch (e) { /* sem sessionStorage: comportamento antigo */ }
  });

  function resolverRascunhoPendente() {
    var bruto;
    try { bruto = sessionStorage.getItem("athenai:rascunho:pendente"); }
    catch (e) { return; }
    if (!bruto) return;
    try { sessionStorage.removeItem("athenai:rascunho:pendente"); } catch (e) { /* ok */ }
    var chaves;
    try { chaves = JSON.parse(bruto); } catch (e) { return; }
    if (!Array.isArray(chaves)) return;
    // erro do servidor na volta do envio → mantém o rascunho;
    // volta sem erro → envio aceito, descarta o rascunho
    var houveErro = document.querySelector(".alerta-erro, .alerta-danger, .saida-status.erro");
    if (houveErro) return;
    for (var i = 0; i < chaves.length; i++) apagarRascunho(chaves[i]);
  }

  document.addEventListener("input", function (evt) {
    var campo = evt.target;
    if (!campo || !campo.dataset || !campo.dataset.rascunho) return;
    if (campo.type === "file") return;
    gravarRascunho(campo.dataset.rascunho, campo.value);
  });

  document.addEventListener("htmx:afterRequest", function (evt) {
    if (!evt.detail || !evt.detail.successful) return;
    var elt = evt.detail.elt;
    var form = elt && (elt.form || (elt.closest ? elt.closest("form") : null));
    if (!form) return;
    var campos = form.querySelectorAll("[data-rascunho]");
    for (var i = 0; i < campos.length; i++) {
      if (campos[i].type === "file") continue;
      apagarRascunho(campos[i].dataset.rascunho);
      // volta ao valor do HTML (text: vazio; number com default: o default)
      campos[i].value = campos[i].defaultValue || "";
    }
  });

  function restaurarRascunhos(raiz) {
    var campos = (raiz || document).querySelectorAll("[data-rascunho]");
    for (var i = 0; i < campos.length; i++) {
      if (campos[i].type === "file") continue;
      var valor = lerRascunho(campos[i].dataset.rascunho);
      // `data-rascunho-forcar`: campo com valor padrão no HTML (ex.: Top-K)
      // também restaura — o padrão não pode apagar o que a pessoa escolheu
      var forcar = campos[i].hasAttribute("data-rascunho-forcar");
      if (valor !== null && valor !== "" && (!campos[i].value || forcar)) campos[i].value = valor;
    }
  }

  /* --- 11. Tour "comece aqui" (ADR-013 P0-3) ------------------------------
     O painel já nasce oculto no servidor quando não é para mostrá-lo.
     Aqui: o botão "Ocultar" guarda a decisão e some com o painel — a
     decisão sobrevive a recarregar sem depender do servidor. */
  document.addEventListener("click", function (evt) {
    var alvo = evt.target;
    if (!alvo || !alvo.closest) return;
    var botao = alvo.closest("#tourFechar");
    if (!botao) return;
    var painel = document.getElementById("tourComeceAqui");
    if (painel) painel.remove();
    try { localStorage.setItem("athenai:tour:oculto", "1"); } catch (e) { /* ok */ }
  });

  (function esconderTourSalvo() {
    try {
      if (localStorage.getItem("athenai:tour:oculto") !== "1") return;
    } catch (e) { return; }
    var painel = document.getElementById("tourComeceAqui");
    if (painel) painel.remove();
  })();

  /* --- 12. Liga a página --------------------------------------------------- */
  function iniciar() {
    observarRevelacao();
    ativarMetricas(document);
    // pendente antes de restaurar: envio aceito descarta o rascunho ANTES
    // de ele ser recolocado no campo
    resolverRascunhoPendente();
    restaurarRascunhos(document);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }

  // conteúdo injetado por HTMX sem `htmx:afterSwap` (casos de innerHTML puro)
  document.addEventListener("htmx:load", iniciar);
})();
