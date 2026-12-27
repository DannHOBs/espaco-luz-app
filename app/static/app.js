/* Espaço Luz – comportamentos da interface. Funciona sem internet e sem bibliotecas. */
(function () {
  "use strict";

  /* ---------- Funções puras (testadas à parte) ---------- */
  function normalizar(texto) {
    return String(texto || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim();
  }

  // Mostra/esconde as linhas de uma tabela conforme o texto buscado e o atendimento escolhido.
  // Devolve quantas linhas ficaram visíveis.
  function filtrarLinhas(linhas, termo, servico) {
    var busca = normalizar(termo);
    var visiveis = 0;
    linhas.forEach(function (linha) {
      var nomeOk = normalizar(linha.dataset.nome).indexOf(busca) !== -1;
      var servicoOk = !servico || linha.dataset.servico === servico;
      linha.hidden = !(nomeOk && servicoOk);
      if (!linha.hidden) { visiveis += 1; }
    });
    return visiveis;
  }

  function plural(n, singular, pluralTexto) {
    return n + " " + (n === 1 ? singular : pluralTexto);
  }

  // A grade da agenda vai das 06h às 22h, em unidades de 5 minutos.
  // Devolve a unidade (0 a 191) de um horário, ou -1 se estiver fora da grade.
  var INICIO_GRADE = 6 * 60, FIM_GRADE = 22 * 60, UNIDADE = 5;
  function unidadeDaGrade(minutosDoDia) {
    if (minutosDoDia < INICIO_GRADE || minutosDoDia >= FIM_GRADE) { return -1; }
    return Math.floor((minutosDoDia - INICIO_GRADE) / UNIDADE);
  }

  // Clique num espaço livre da grade: devolve o horário (em minutos do dia) arredondado para baixo, de 15 em 15
  // minutos. 'y' é a distância do clique até o topo da coluna e 'altura' a altura da coluna inteira (06h às 22h).
  var PASSO_DO_CLIQUE = 15;
  function horarioDoClique(y, altura) {
    if (!(altura > 0)) { return null; }
    var minutos = INICIO_GRADE + (Math.max(0, y) / altura) * (FIM_GRADE - INICIO_GRADE);
    minutos = Math.floor(minutos / PASSO_DO_CLIQUE) * PASSO_DO_CLIQUE;
    return Math.min(minutos, FIM_GRADE - PASSO_DO_CLIQUE);
  }

  function doisDigitos(n) { return (n < 10 ? "0" : "") + n; }
  function textoDaHora(minutos) { return doisDigitos(Math.floor(minutos / 60)) + ":" + doisDigitos(minutos % 60); }
  function dataISO(d) { return d.getFullYear() + "-" + doisDigitos(d.getMonth() + 1) + "-" + doisDigitos(d.getDate()); }

  // Coloca 'texto' no lugar da seleção (ou na posição do cursor) de um campo de texto.
  // Devolve o valor novo e onde o cursor fica, logo depois do que foi inserido.
  function inserirTexto(valor, inicio, fim, texto) {
    valor = String(valor || "");
    inicio = typeof inicio === "number" ? Math.max(0, Math.min(inicio, valor.length)) : valor.length;
    fim = typeof fim === "number" ? Math.max(inicio, Math.min(fim, valor.length)) : inicio;
    return { valor: valor.slice(0, inicio) + texto + valor.slice(fim), cursor: inicio + texto.length };
  }

  // Copia as faixas de horário de um dia para os outros dias marcados (cadastro do profissional).
  // 'linhas' são as linhas dos dias; só recebem os horários as que estiverem com o dia marcado.
  function copiarHorarios(origem, linhas) {
    var valores = Array.prototype.slice.call(origem.querySelectorAll("input[type=time]")).map(function (campo) { return campo.value; });
    var copiadas = 0;
    linhas.forEach(function (linha) {
      if (linha === origem) { return; }
      var caixa = linha.querySelector("input[type=checkbox]");
      if (!caixa || !caixa.checked) { return; }
      linha.querySelectorAll("input[type=time]").forEach(function (campo, i) { campo.value = valores[i] || ""; });
      copiadas += 1;
    });
    return copiadas;
  }

  // Bloqueio por inatividade: true quando passou o limite (em segundos) desde o último uso (tempos em milissegundos).
  function passouDoLimite(ultimoUso, agora, limiteSegundos) {
    return limiteSegundos > 0 && agora - ultimoUso >= limiteSegundos * 1000;
  }

  window.EspacoLuz = { normalizar: normalizar, filtrarLinhas: filtrarLinhas, plural: plural, unidadeDaGrade: unidadeDaGrade,
                       copiarHorarios: copiarHorarios, horarioDoClique: horarioDoClique, textoDaHora: textoDaHora,
                       inserirTexto: inserirTexto, passouDoLimite: passouDoLimite };

  /* ---------- Menu lateral recolhível ---------- */
  var app = document.getElementById("app");
  function lerMenu() { try { return window.localStorage.getItem("espacoluz_menu"); } catch (e) { return null; } }
  function guardarMenu(valor) { try { window.localStorage.setItem("espacoluz_menu", valor); } catch (e) { /* sem armazenamento: tudo bem */ } }
  if (app && lerMenu() === "recolhido") {
    app.classList.add("recolhido");
    var botaoMenu = document.querySelector("[data-recolher]");
    if (botaoMenu) { botaoMenu.setAttribute("aria-expanded", "false"); }
  }

  /* ---------- Janelas de diálogo ---------- */
  function abrirDialogo(d) {
    if (!d) { return; }
    if (typeof d.showModal === "function") { d.showModal(); } else { d.setAttribute("open", ""); }
  }
  function fecharDialogo(d) {
    if (!d) { return; }
    if (typeof d.close === "function") { d.close(); } else { d.removeAttribute("open"); }
  }

  // Clique num espaço livre da grade: abre "Novo agendamento" com o dia e o horário já preenchidos.
  // Um horário de hoje que já passou não abre (para isso continua o botão Agendar). Devolve true se abriu.
  function agendarNoHorario(coluna, clienteY, agora) {
    var dialogo = document.getElementById("dlg-agendar");
    var campoData = document.getElementById("d"), campoHora = document.getElementById("h");
    if (!dialogo || !campoData || !campoHora || !coluna.getBoundingClientRect) { return false; }
    var caixa = coluna.getBoundingClientRect();
    var minutos = horarioDoClique(clienteY - caixa.top, caixa.height);
    if (minutos === null) { return false; }
    var dia = coluna.getAttribute("data-agendar");
    agora = agora || new Date();
    if (dia === dataISO(agora) && minutos + PASSO_DO_CLIQUE <= agora.getHours() * 60 + agora.getMinutes()) { return false; }
    campoData.value = dia;
    campoHora.value = textoDaHora(minutos);
    abrirDialogo(dialogo);
    return true;
  }

  // Horário "livre" da grade: já se sabe a hora certa, não depende de onde a pessoa clicou.
  function agendarNoLivre(botao) {
    var coluna = botao.closest("[data-agendar]"), dialogo = document.getElementById("dlg-agendar");
    if (!coluna || !dialogo) { return; }
    document.getElementById("d").value = coluna.getAttribute("data-agendar");
    document.getElementById("h").value = botao.getAttribute("data-livre");
    abrirDialogo(dialogo);
  }

  var formPendente = null;
  function pedirConfirmacao(botao) {
    var dialogo = document.getElementById("dlg-confirmar");
    if (!dialogo) { return true; }
    formPendente = botao.form;
    document.getElementById("dlg-confirmar-titulo").textContent = botao.getAttribute("data-confirmar-titulo") || "Confirmar";
    document.getElementById("dlg-confirmar-texto").textContent = botao.getAttribute("data-confirmar") || "Deseja continuar?";
    document.getElementById("dlg-confirmar-sim").textContent = botao.getAttribute("data-confirmar-botao") || "Confirmar";
    abrirDialogo(dialogo);
    return false;
  }

  document.addEventListener("click", function (ev) {
    var alvo = ev.target;
    if (!alvo.closest) { return; }

    var recolher = alvo.closest("[data-recolher]");
    if (recolher && app) {
      var recolhido = app.classList.toggle("recolhido");
      recolher.setAttribute("aria-expanded", recolhido ? "false" : "true");
      guardarMenu(recolhido ? "recolhido" : "aberto");
      return;
    }
    var privado = alvo.closest("[data-privado]");
    if (privado) {                                    // borra os nomes; o servidor lê o cookie nas próximas telas
      var escondido = document.body.classList.toggle("privado");
      privado.setAttribute("aria-pressed", escondido ? "true" : "false");
      document.cookie = "luz_privado=" + (escondido ? "1" : "0") + "; path=/; SameSite=Lax";
      if (escondido) { document.querySelectorAll(".evento[title]").forEach(function (e) { e.removeAttribute("title"); }); }
      return;
    }
    var livre = alvo.closest("[data-livre]");
    if (livre) { agendarNoLivre(livre); return; }
    var copiar = alvo.closest("[data-copiar-horarios]");
    if (copiar) {
      var origem = copiar.closest(".dia-disp"), conjunto = copiar.closest("fieldset");
      if (origem && conjunto) { copiarHorarios(origem, Array.prototype.slice.call(conjunto.querySelectorAll(".dia-disp"))); }
      return;
    }
    var copiarTexto = alvo.closest("[data-copiar-texto]");
    if (copiarTexto) {
      var origemTexto = document.getElementById(copiarTexto.getAttribute("data-copiar-texto"));
      if (origemTexto) {
        origemTexto.focus();
        origemTexto.select();
        var pronto = function () { copiarTexto.textContent = "Copiado"; };
        if (window.navigator && window.navigator.clipboard && window.navigator.clipboard.writeText) {
          window.navigator.clipboard.writeText(origemTexto.value).then(pronto, function () { /* o texto já está selecionado: Ctrl+C */ });
        } else if (document.execCommand && document.execCommand("copy")) { pronto(); }
      }
      return;
    }
    if (alvo.closest("[data-imprimir]")) { window.print(); return; }
    var marcador = alvo.closest("[data-inserir-marcador]");
    if (marcador) {                                   // banco de termos: põe a marcação onde está o cursor
      var campoTexto = document.getElementById(marcador.getAttribute("data-campo"));
      if (campoTexto) {
        var r = inserirTexto(campoTexto.value, campoTexto.selectionStart, campoTexto.selectionEnd,
                             marcador.getAttribute("data-inserir-marcador"));
        campoTexto.value = r.valor;
        if (campoTexto.focus) { campoTexto.focus(); }
        if (campoTexto.setSelectionRange) { campoTexto.setSelectionRange(r.cursor, r.cursor); }
      }
      return;
    }
    var abrir = alvo.closest("[data-abrir-dialogo]");
    if (abrir) { abrirDialogo(document.getElementById(abrir.getAttribute("data-abrir-dialogo"))); return; }

    var fechar = alvo.closest("[data-fechar-dialogo]");
    if (fechar) { fecharDialogo(fechar.closest("dialog")); formPendente = null; return; }

    if (alvo.closest("#dlg-confirmar-sim")) {
      var form = formPendente;
      formPendente = null;
      fecharDialogo(document.getElementById("dlg-confirmar"));
      if (form) { form.submit(); }
      return;
    }
    var confirmar = alvo.closest("[data-confirmar]");
    if (confirmar && confirmar.form) { ev.preventDefault(); pedirConfirmacao(confirmar); return; }

    // Os blocos de atendimento já foram tratados acima (abrem os detalhes); aqui só o espaço livre da coluna.
    var coluna = alvo.closest("[data-agendar]");
    if (coluna && typeof ev.clientY === "number" && agendarNoHorario(coluna, ev.clientY)) { return; }

    // Fecha o menu da conta ao clicar fora dele
    document.querySelectorAll("details.conta[open], details.mais[open]").forEach(function (d) { if (!d.contains(alvo)) { d.removeAttribute("open"); } });
  });

  // Clicar fora da janela de diálogo (no fundo escuro) também fecha
  document.querySelectorAll("dialog").forEach(function (d) {
    d.addEventListener("click", function (ev) { if (ev.target === d) { fecharDialogo(d); } });
  });
  document.querySelectorAll("dialog[data-abrir]").forEach(abrirDialogo);

  // Mensagem para o WhatsApp: se a pessoa mudar o texto, o botão leva o texto mudado.
  document.addEventListener("input", function (ev) {
    var id = ev.target && ev.target.getAttribute && ev.target.getAttribute("data-texto-whatsapp");
    var link = id && document.getElementById(id);
    if (link) { link.href = link.href.split("?")[0] + "?text=" + encodeURIComponent(ev.target.value); }
  });

  /* ---------- Filtros da agenda: enviar ao marcar/desmarcar e buscar na lista de profissionais ---------- */
  document.addEventListener("change", function (ev) {
    var campo = ev.target;
    if (!campo || campo.type !== "checkbox" || !campo.closest) { return; }
    var form = campo.closest("form[data-auto-enviar]");
    if (form) { form.submit(); }
  });

  document.querySelectorAll("[data-filtrar-lista]").forEach(function (campo) {
    var lista = document.getElementById(campo.getAttribute("data-filtrar-lista"));
    if (!lista) { return; }
    var itens = Array.prototype.slice.call(lista.querySelectorAll("[data-nome]"));
    campo.addEventListener("input", function () { filtrarLinhas(itens, campo.value, ""); });
    campo.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); } });
  });

  /* ---------- Grade da agenda: rolar até o horário que importa e manter a linha de "agora" ---------- */
  var rolagem = document.querySelector("[data-rolagem-grade]");
  if (rolagem) {
    var corpo = rolagem.querySelector(".grade-corpo");
    var alvo = rolagem.querySelector("[data-linha-agora]") || rolagem.querySelector(".evento");
    if (corpo && alvo && alvo.getBoundingClientRect) {
      var distancia = alvo.getBoundingClientRect().top - corpo.getBoundingClientRect().top;
      rolagem.scrollTop = Math.max(0, distancia - 80);
    }
    var linha = rolagem.querySelector("[data-linha-agora]");
    if (linha) {
      window.setInterval(function () {
        var agora = new Date();
        var unidade = unidadeDaGrade(agora.getHours() * 60 + agora.getMinutes());
        if (unidade >= 0) { linha.className = "linha-agora i" + unidade; }
      }, 60000);
    }
  }

  /* ---------- Busca e filtro na tabela de pacientes ---------- */
  document.querySelectorAll("[data-filtro-busca]").forEach(function (campo) {
    var idTabela = campo.getAttribute("data-filtro-busca");
    var tabela = document.getElementById(idTabela);
    if (!tabela) { return; }
    var selecao = document.querySelector('[data-filtro-servico="' + idTabela + '"]');
    var contagem = document.getElementById("contagem-" + idTabela);
    var vazio = document.getElementById("sem-resultados-" + idTabela);
    var linhas = Array.prototype.slice.call(tabela.querySelectorAll("tbody tr"));
    function aplicar() {
      var n = filtrarLinhas(linhas, campo.value, selecao ? selecao.value : "");
      if (contagem) { contagem.textContent = plural(n, "paciente", "pacientes"); }
      if (vazio) { vazio.hidden = n !== 0 || linhas.length === 0; }
    }
    campo.addEventListener("input", aplicar);
    if (selecao) { selecao.addEventListener("change", aplicar); }
  });

  /* ---------- Bloqueio por inatividade ---------- */
  // Parado por muito tempo: a tela com dados de pacientes sai da frente e o sistema pede a senha de novo (o servidor
  // confere o mesmo limite). Enquanto a pessoa digita um texto longo sem trocar de tela, avisa o servidor no máximo
  // uma vez por minuto, para a sessão não vencer no meio da escrita.
  var limiteInatividade = Number(document.body && document.body.getAttribute("data-inatividade"));
  if (limiteInatividade > 0) {
    var ultimoUso = Date.now(), ultimoAviso = Date.now();
    var registrarUso = function () {
      ultimoUso = Date.now();
      if (ultimoUso - ultimoAviso >= 60000 && window.fetch) {
        ultimoAviso = ultimoUso;
        window.fetch("/sessao/ativa", { credentials: "same-origin", cache: "no-store" }).catch(function () { /* o servidor confere de novo na próxima tela */ });
      }
    };
    ["keydown", "mousedown", "mousemove", "wheel", "touchstart", "scroll"].forEach(function (nome) {
      document.addEventListener(nome, registrarUso, { passive: true, capture: true });
    });
    window.setInterval(function () {
      if (passouDoLimite(ultimoUso, Date.now(), limiteInatividade)) {
        window.location.replace("/bloquear?voltar=" + encodeURIComponent(window.location.pathname + window.location.search));
      }
    }, 10000);
  }
})();
