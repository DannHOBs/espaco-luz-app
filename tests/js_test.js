// Testes da lógica de app/static/app.js com um "navegador de mentira" (sem bibliotecas).
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const origem = fs.readFileSync(path.join(__dirname, "..", "app", "static", "app.js"), "utf8");

function elemento(seletores = [], extra = {}) {
  const classes = new Set();
  const el = {
    attrs: {}, hidden: false, textContent: "", value: "", dataset: {}, chamadas: [],
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
      toggle(c) { if (classes.has(c)) { classes.delete(c); return false; } classes.add(c); return true; },
    },
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    closest(sel) { return seletores.includes(sel) ? this : null; },
    contains(o) { return o === this; },
    addEventListener(tipo, fn) { this.ouvintes = this.ouvintes || {}; this.ouvintes[tipo] = fn; },
    showModal() { this.chamadas.push("showModal"); this.attrs.open = ""; },
    close() { this.chamadas.push("close"); delete this.attrs.open; },
    submit() { this.chamadas.push("submit"); },
  };
  return Object.assign(el, extra);
}

// 'corpo' é o <body> da página e 'relogio.t' o "agora" em milissegundos (para testar o bloqueio por inatividade).
function carregar({ ids = {}, consultas = {}, seletor = {}, armazenamento = {}, corpo, relogio } = {}) {
  const ouvintes = {};
  const documento = {
    body: corpo,
    getElementById: (id) => ids[id] || null,
    querySelector: (sel) => seletor[sel] || null,
    querySelectorAll: (sel) => consultas[sel] || [],
    addEventListener: (tipo, fn) => { ouvintes[tipo] = fn; },
  };
  const intervalos = [];
  const pedidos = [];
  const janela = {
    localStorage: {
      getItem: (k) => (k in armazenamento ? armazenamento[k] : null),
      setItem: (k, v) => { armazenamento[k] = v; },
    },
    setInterval: (fn, ms) => { intervalos.push({ fn, ms }); return intervalos.length; },
    fetch: (url) => { pedidos.push(url); return Promise.resolve(); },
    location: { pathname: "/paciente/7", search: "?aba=evolucoes", destino: null, replace(u) { this.destino = u; } },
  };
  const contexto = { window: janela, document: documento };
  if (relogio) {
    class DataFalsa extends Date {}
    DataFalsa.now = () => relogio.t;
    contexto.Date = DataFalsa;
  }
  vm.createContext(contexto);
  vm.runInContext(origem, contexto);
  return { EL: janela.EspacoLuz, clicar: (ev) => ouvintes.click(ev), mudar: (ev) => ouvintes.change(ev), armazenamento, intervalos,
           ouvintes, pedidos, janela };
}

let total = 0;
function teste(nome, fn) { fn(); total += 1; console.log("ok -", nome); }

teste("botão Imprimir chama a impressão do navegador (sem script embutido na página)", () => {
  let impressoes = 0;
  const { clicar } = carregar();
  const botao = elemento([], { closest: (sel) => (sel === "[data-imprimir]" ? botao : null) });
  const contexto = vm.createContext({ window: { print() { impressoes += 1; }, setInterval() {}, localStorage: { getItem() { return null; }, setItem() {} } },
    document: { getElementById: () => null, querySelector: () => null, querySelectorAll: () => [], addEventListener(t, f) { if (t === "click") { contexto.clique = f; } } } });
  vm.runInContext(origem, contexto);
  contexto.clique({ target: botao, preventDefault() {} });
  assert.strictEqual(impressoes, 1);
  void clicar;
});

teste("normalizar tira acentos, maiúsculas e espaços", () => {
  const { EL } = carregar();
  assert.strictEqual(EL.normalizar("  JOÃO Álvaro "), "joao alvaro");
  assert.strictEqual(EL.normalizar(null), "");
});

teste("plural", () => {
  const { EL } = carregar();
  assert.strictEqual(EL.plural(1, "paciente", "pacientes"), "1 paciente");
  assert.strictEqual(EL.plural(0, "paciente", "pacientes"), "0 pacientes");
  assert.strictEqual(EL.plural(7, "paciente", "pacientes"), "7 pacientes");
});

const linhas = () => [
  elemento([], { dataset: { nome: "João Silva", servico: "ABA" } }),
  elemento([], { dataset: { nome: "Maria Álvares", servico: "Avaliação" } }),
  elemento([], { dataset: { nome: "Joana Dias", servico: "ABA" } }),
];

teste("filtrarLinhas: busca sem acento e sem diferenciar maiúsculas", () => {
  const { EL } = carregar();
  const l = linhas();
  assert.strictEqual(EL.filtrarLinhas(l, "JOAO", ""), 1);
  assert.deepStrictEqual(l.map((x) => x.hidden), [false, true, true]);
  assert.strictEqual(EL.filtrarLinhas(l, "alvares", ""), 1);
  assert.deepStrictEqual(l.map((x) => x.hidden), [true, false, true]);
  assert.strictEqual(EL.filtrarLinhas(l, "jo", ""), 2);
});

teste("filtrarLinhas: filtro por atendimento e combinado com a busca", () => {
  const { EL } = carregar();
  const l = linhas();
  assert.strictEqual(EL.filtrarLinhas(l, "", "ABA"), 2);
  assert.strictEqual(EL.filtrarLinhas(l, "joana", "ABA"), 1);
  assert.strictEqual(EL.filtrarLinhas(l, "maria", "ABA"), 0);
  assert.strictEqual(EL.filtrarLinhas(l, "", ""), 3);
  assert.ok(l.every((x) => !x.hidden));
});

teste("a tabela é ligada ao campo de busca, ao filtro, à contagem e à mensagem de vazio", () => {
  const l = linhas();
  const tabela = elemento([], { querySelectorAll: () => l });
  const campo = elemento([], { value: "" });
  campo.attrs["data-filtro-busca"] = "tabela-pacientes";
  const selecao = elemento([], { value: "" });
  const contagem = elemento(), vazio = elemento();
  vazio.hidden = true;
  carregar({
    ids: { "tabela-pacientes": tabela, "contagem-tabela-pacientes": contagem, "sem-resultados-tabela-pacientes": vazio },
    consultas: { "[data-filtro-busca]": [campo] },
    seletor: { '[data-filtro-servico="tabela-pacientes"]': selecao },
  });
  campo.value = "joao";
  campo.ouvintes.input();
  assert.strictEqual(contagem.textContent, "1 paciente");
  assert.strictEqual(vazio.hidden, true);
  campo.value = "zzz";
  campo.ouvintes.input();
  assert.strictEqual(contagem.textContent, "0 pacientes");
  assert.strictEqual(vazio.hidden, false);
  campo.value = "";
  selecao.value = "Avaliação";
  selecao.ouvintes.change();
  assert.strictEqual(contagem.textContent, "1 paciente");
});

teste("menu lateral: recolher, lembrar a escolha e restaurar ao reabrir", () => {
  const app = elemento();
  const botao = elemento(["[data-recolher]"]);
  const armazenamento = {};
  const { clicar } = carregar({ ids: { app }, seletor: { "[data-recolher]": botao }, armazenamento });
  clicar({ target: botao, preventDefault() {} });
  assert.ok(app.classList.contains("recolhido"));
  assert.strictEqual(botao.attrs["aria-expanded"], "false");
  assert.strictEqual(armazenamento.espacoluz_menu, "recolhido");
  clicar({ target: botao, preventDefault() {} });
  assert.ok(!app.classList.contains("recolhido"));
  assert.strictEqual(armazenamento.espacoluz_menu, "aberto");
  // reabrindo o programa com a escolha guardada
  const app2 = elemento(), botao2 = elemento(["[data-recolher]"]);
  carregar({ ids: { app: app2 }, seletor: { "[data-recolher]": botao2 }, armazenamento: { espacoluz_menu: "recolhido" } });
  assert.ok(app2.classList.contains("recolhido"));
  assert.strictEqual(botao2.attrs["aria-expanded"], "false");
});

teste("menu lateral continua funcionando se o armazenamento do navegador estiver bloqueado", () => {
  const app = elemento(), botao = elemento(["[data-recolher]"]);
  const contexto = {
    window: { setInterval() {}, localStorage: { getItem() { throw new Error("bloqueado"); }, setItem() { throw new Error("bloqueado"); } } },
    document: { getElementById: (id) => (id === "app" ? app : null), querySelector: (sel) => (sel === "[data-recolher]" ? botao : null), querySelectorAll: () => [], addEventListener(t, f) { if (t === "click") { contexto.clique = f; } } },
  };
  vm.createContext(contexto);
  vm.runInContext(origem, contexto);
  contexto.clique({ target: botao, preventDefault() {} });
  assert.ok(app.classList.contains("recolhido"));
});

teste("janela de confirmação: só envia o formulário depois de confirmar", () => {
  const dialogo = elemento(), titulo = elemento(), texto = elemento(), sim = elemento(["#dlg-confirmar-sim"]);
  const form = elemento();
  const botaoCancelar = elemento(["[data-confirmar]"], { form });
  botaoCancelar.attrs = { "data-confirmar": "Cancelar o atendimento de Ana?", "data-confirmar-titulo": "Cancelar atendimento", "data-confirmar-botao": "Cancelar atendimento" };
  const voltar = elemento(["[data-fechar-dialogo]"]);
  voltar.closest = (sel) => (sel === "[data-fechar-dialogo]" ? voltar : sel === "dialog" ? dialogo : null);
  const { clicar } = carregar({ ids: { "dlg-confirmar": dialogo, "dlg-confirmar-titulo": titulo, "dlg-confirmar-texto": texto, "dlg-confirmar-sim": sim } });

  let impediu = false;
  clicar({ target: botaoCancelar, preventDefault() { impediu = true; } });
  assert.ok(impediu, "o envio direto precisa ser impedido");
  assert.deepStrictEqual(form.chamadas, []);
  assert.ok(dialogo.chamadas.includes("showModal"));
  assert.strictEqual(texto.textContent, "Cancelar o atendimento de Ana?");
  assert.strictEqual(titulo.textContent, "Cancelar atendimento");
  assert.strictEqual(sim.textContent, "Cancelar atendimento");

  clicar({ target: voltar, preventDefault() {} });            // "Voltar": não envia
  clicar({ target: sim, preventDefault() {} });                 // confirmar sem pedido pendente: nada
  assert.deepStrictEqual(form.chamadas, []);

  clicar({ target: botaoCancelar, preventDefault() {} });
  clicar({ target: sim, preventDefault() {} });                 // confirmar: envia uma vez
  assert.deepStrictEqual(form.chamadas, ["submit"]);
  clicar({ target: sim, preventDefault() {} });                 // segundo clique não reenvia
  assert.deepStrictEqual(form.chamadas, ["submit"]);
});

teste("botões de abrir e fechar janela, e abertura automática", () => {
  const dialogo = elemento();
  const abrir = elemento(["[data-abrir-dialogo]"]);
  abrir.attrs["data-abrir-dialogo"] = "dlg-x";
  const fechar = elemento(["[data-fechar-dialogo]"]);
  fechar.closest = (sel) => (sel === "[data-fechar-dialogo]" ? fechar : sel === "dialog" ? dialogo : null);
  const auto = elemento();
  carregar({ ids: { "dlg-x": dialogo }, consultas: { "dialog[data-abrir]": [auto] } });
  assert.deepStrictEqual(auto.chamadas, ["showModal"]);
  const { clicar } = carregar({ ids: { "dlg-x": dialogo } });
  clicar({ target: abrir, preventDefault() {} });
  assert.deepStrictEqual(dialogo.chamadas, ["showModal"]);
  clicar({ target: fechar, preventDefault() {} });
  assert.deepStrictEqual(dialogo.chamadas, ["showModal", "close"]);
});

teste("sem suporte a <dialog> (navegador antigo) a janela ainda abre", () => {
  const dialogo = { attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } };
  const abrir = elemento(["[data-abrir-dialogo]"]);
  abrir.attrs["data-abrir-dialogo"] = "dlg-x";
  const { clicar } = carregar({ ids: { "dlg-x": dialogo } });
  clicar({ target: abrir, preventDefault() {} });
  assert.ok("open" in dialogo.attrs);
});


teste("unidadeDaGrade: posição de um horário na grade das 06h às 22h", () => {
  const { EL } = carregar();
  assert.strictEqual(EL.unidadeDaGrade(6 * 60), 0);
  assert.strictEqual(EL.unidadeDaGrade(6 * 60 + 5), 1);
  assert.strictEqual(EL.unidadeDaGrade(6 * 60 + 4), 0);
  assert.strictEqual(EL.unidadeDaGrade(8 * 60), 24);
  assert.strictEqual(EL.unidadeDaGrade(21 * 60 + 59), 191);
  assert.strictEqual(EL.unidadeDaGrade(22 * 60), -1);
  assert.strictEqual(EL.unidadeDaGrade(5 * 60 + 59), -1);
  assert.strictEqual(EL.unidadeDaGrade(0), -1);
});

teste("filtros da agenda: marcar ou desmarcar envia o formulário; digitar na busca não", () => {
  const form = elemento();
  const { mudar } = carregar();
  const caixa = elemento([], { type: "checkbox" });
  caixa.closest = (sel) => (sel === "form[data-auto-enviar]" ? form : null);
  mudar({ target: caixa });
  assert.deepStrictEqual(form.chamadas, ["submit"]);
  const busca = elemento([], { type: "search" });
  busca.closest = (sel) => (sel === "form[data-auto-enviar]" ? form : null);
  mudar({ target: busca });
  assert.deepStrictEqual(form.chamadas, ["submit"], "campo de busca não pode enviar sozinho");
  const solta = elemento([], { type: "checkbox" });          // caixa fora do formulário de filtros
  mudar({ target: solta });
  assert.deepStrictEqual(form.chamadas, ["submit"]);
});

teste("lista de profissionais: busca sem acento e Enter não envia o formulário", () => {
  const itens = [
    elemento([], { dataset: { nome: "Dra. Beatriz Maia" } }),
    elemento([], { dataset: { nome: "Bruno Fono" } }),
    elemento([], { dataset: { nome: "Sem profissional definido" } }),
  ];
  const lista = elemento([], { querySelectorAll: () => itens });
  const campo = elemento([], { value: "" });
  campo.attrs["data-filtrar-lista"] = "lista-profs";
  carregar({ ids: { "lista-profs": lista }, consultas: { "[data-filtrar-lista]": [campo] } });
  campo.value = "BEATRIZ";
  campo.ouvintes.input();
  assert.deepStrictEqual(itens.map((x) => x.hidden), [false, true, true]);
  campo.value = "sem";
  campo.ouvintes.input();
  assert.deepStrictEqual(itens.map((x) => x.hidden), [true, true, false]);
  campo.value = "";
  campo.ouvintes.input();
  assert.ok(itens.every((x) => !x.hidden));
  let impediu = false;
  campo.ouvintes.keydown({ key: "Enter", preventDefault() { impediu = true; } });
  assert.ok(impediu);
  impediu = false;
  campo.ouvintes.keydown({ key: "a", preventDefault() { impediu = true; } });
  assert.ok(!impediu);
});

function grade({ comLinha }) {
  const topo = (t) => ({ getBoundingClientRect: () => ({ top: t }) });
  const corpo = elemento([], topo(100));
  const linha = elemento([], Object.assign({ className: "linha-agora i10" }, topo(500)));
  const evento = elemento([], topo(340));
  const mapa = { ".grade-corpo": corpo, ".evento": evento };
  if (comLinha) { mapa["[data-linha-agora]"] = linha; }
  const rolagem = elemento([], { scrollTop: 0, querySelector: (sel) => mapa[sel] || null });
  return { rolagem, linha };
}

teste("grade da agenda: rola até a linha de agora (ou o primeiro atendimento) e mantém a linha atualizada", () => {
  let g = grade({ comLinha: true });
  let r = carregar({ seletor: { "[data-rolagem-grade]": g.rolagem } });
  assert.strictEqual(g.rolagem.scrollTop, 500 - 100 - 80);
  assert.strictEqual(r.intervalos.length, 1);
  assert.strictEqual(r.intervalos[0].ms, 60000);
  r.intervalos[0].fn();
  const agora = new Date();
  const un = r.EL.unidadeDaGrade(agora.getHours() * 60 + agora.getMinutes());
  assert.strictEqual(g.linha.className, un >= 0 ? "linha-agora i" + un : "linha-agora i10");

  g = grade({ comLinha: false });           // sem a linha de "agora": vai ao primeiro atendimento
  r = carregar({ seletor: { "[data-rolagem-grade]": g.rolagem } });
  assert.strictEqual(g.rolagem.scrollTop, 340 - 100 - 80);
  assert.strictEqual(r.intervalos.length, 0);
});

teste("grade da agenda: nunca rola para posição negativa e funciona sem atendimentos", () => {
  const topo = (t) => ({ getBoundingClientRect: () => ({ top: t }) });
  const corpo = elemento([], topo(100)), evento = elemento([], topo(120));
  const rolagem = elemento([], { scrollTop: 50, querySelector: (sel) => ({ ".grade-corpo": corpo, ".evento": evento })[sel] || null });
  carregar({ seletor: { "[data-rolagem-grade]": rolagem } });
  assert.strictEqual(rolagem.scrollTop, 0);
  const vazia = elemento([], { scrollTop: 7, querySelector: (sel) => (sel === ".grade-corpo" ? corpo : null) });
  carregar({ seletor: { "[data-rolagem-grade]": vazia } });
  assert.strictEqual(vazia.scrollTop, 7);
});

function linhaDia(marcado, valores) {
  const campos = valores.map((v) => elemento([], { value: v }));
  const caixa = elemento([], { checked: marcado });
  const linha = elemento([], {
    querySelector: (sel) => (sel === "input[type=checkbox]" ? caixa : null),
    querySelectorAll: (sel) => (sel === "input[type=time]" ? campos : []),
  });
  return { linha, campos, caixa };
}

teste("copiar horários: vai só para os outros dias marcados", () => {
  const { EL } = carregar();
  const seg = linhaDia(true, ["08:00", "12:00", "13:00", "17:00", "", ""]);
  const ter = linhaDia(false, ["", "", "", "", "", ""]);
  const qua = linhaDia(true, ["", "", "", "", "", ""]);
  const sex = linhaDia(true, ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00"]);   // será sobrescrita
  const copiadas = EL.copiarHorarios(seg.linha, [seg.linha, ter.linha, qua.linha, sex.linha]);
  assert.strictEqual(copiadas, 2);
  assert.deepStrictEqual(qua.campos.map((c) => c.value), ["08:00", "12:00", "13:00", "17:00", "", ""]);
  assert.deepStrictEqual(sex.campos.map((c) => c.value), ["08:00", "12:00", "13:00", "17:00", "", ""]);
  assert.deepStrictEqual(ter.campos.map((c) => c.value), ["", "", "", "", "", ""], "dia desmarcado não recebe");
  assert.deepStrictEqual(seg.campos.map((c) => c.value), ["08:00", "12:00", "13:00", "17:00", "", ""], "a origem não muda");
});

teste("copiar horários: faixas vazias da origem limpam as do destino; sem outros dias marcados não copia nada", () => {
  const { EL } = carregar();
  const origem = linhaDia(true, ["08:00", "12:00", "", "", "", ""]);
  const destino = linhaDia(true, ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00"]);
  EL.copiarHorarios(origem.linha, [origem.linha, destino.linha]);
  assert.deepStrictEqual(destino.campos.map((c) => c.value), ["08:00", "12:00", "", "", "", ""]);
  const sozinha = linhaDia(true, ["08:00", "12:00", "", "", "", ""]);
  assert.strictEqual(EL.copiarHorarios(sozinha.linha, [sozinha.linha]), 0);
});

teste("o botão 'Copiar para os dias marcados' copia pela linha e pelo grupo certos", () => {
  const seg = linhaDia(true, ["08:00", "12:00", "", "", "", ""]);
  const qua = linhaDia(true, ["", "", "", "", "", ""]);
  const conjunto = elemento([], { querySelectorAll: (sel) => (sel === ".dia-disp" ? [seg.linha, qua.linha] : []) });
  const botao = elemento(["[data-copiar-horarios]"]);
  botao.closest = (sel) => (sel === "[data-copiar-horarios]" ? botao : sel === ".dia-disp" ? seg.linha : sel === "fieldset" ? conjunto : null);
  const { clicar } = carregar();
  clicar({ target: botao, preventDefault() {} });
  assert.deepStrictEqual(qua.campos.map((c) => c.value), ["08:00", "12:00", "", "", "", ""]);
});

teste("horarioDoClique: posição do clique vira horário, de 15 em 15 minutos, dentro da grade", () => {
  const { EL } = carregar();
  const altura = 960;                                   // 1 pixel = 1 minuto (06h às 22h)
  assert.strictEqual(EL.horarioDoClique(0, altura), 6 * 60);
  assert.strictEqual(EL.horarioDoClique(14, altura), 6 * 60);          // 06h14 -> 06h00
  assert.strictEqual(EL.horarioDoClique(15, altura), 6 * 60 + 15);
  assert.strictEqual(EL.horarioDoClique(8 * 60 + 20, altura), 14 * 60 + 15);  // 14h20 -> 14h15
  assert.strictEqual(EL.horarioDoClique(-30, altura), 6 * 60);         // acima do topo
  assert.strictEqual(EL.horarioDoClique(altura, altura), 21 * 60 + 45); // na borda de baixo: último horário possível
  assert.strictEqual(EL.horarioDoClique(5000, altura), 21 * 60 + 45);
  assert.strictEqual(EL.horarioDoClique(240, 480), 14 * 60);           // outra escala (coluna mais baixa)
  assert.strictEqual(EL.horarioDoClique(10, 0), null);
  assert.strictEqual(EL.textoDaHora(6 * 60), "06:00");
  assert.strictEqual(EL.textoDaHora(14 * 60 + 15), "14:15");
});

function colunaDaGrade(dia, topo, altura) {
  const coluna = elemento(["[data-agendar]"], { getBoundingClientRect: () => ({ top: topo, height: altura }) });
  coluna.attrs["data-agendar"] = dia;
  return coluna;
}

teste("clicar num espaço livre da grade abre o Novo agendamento com o dia e o horário", () => {
  const dialogo = elemento(), data = elemento([], { value: "2030-01-01" }), hora = elemento([], { value: "09:00" });
  const { clicar } = carregar({ ids: { "dlg-agendar": dialogo, d: data, h: hora } });
  const coluna = colunaDaGrade("2099-07-16", 100, 960);
  clicar({ target: coluna, clientY: 100 + 8 * 60 + 20, preventDefault() {} });   // 14h20
  assert.deepStrictEqual(dialogo.chamadas, ["showModal"]);
  assert.strictEqual(data.value, "2099-07-16");
  assert.strictEqual(hora.value, "14:15");
});

teste("clicar na grade de hoje num horário que já passou não abre; no horário atual ou depois abre", () => {
  const agora = new Date();
  const minutosAgora = agora.getHours() * 60 + agora.getMinutes();
  const pad = (n) => (n < 10 ? "0" : "") + n;
  const hoje = agora.getFullYear() + "-" + pad(agora.getMonth() + 1) + "-" + pad(agora.getDate());
  const dialogo = elemento(), data = elemento(), hora = elemento();
  const { clicar } = carregar({ ids: { "dlg-agendar": dialogo, d: data, h: hora } });
  const coluna = colunaDaGrade(hoje, 0, 960);
  if (minutosAgora >= 6 * 60 + 30) {                       // há um horário passado na grade para clicar
    clicar({ target: coluna, clientY: 0, preventDefault() {} });                 // 06h00
    assert.deepStrictEqual(dialogo.chamadas, [], "horário passado não abre");
  }
  if (minutosAgora < 21 * 60 + 45) {
    clicar({ target: coluna, clientY: Math.max(0, minutosAgora - 6 * 60) + 1, preventDefault() {} });
    assert.deepStrictEqual(dialogo.chamadas, ["showModal"], "horário atual abre");
  }
});

teste("clicar no bloco de um atendimento abre os detalhes dele, e não o Novo agendamento", () => {
  const detalhes = elemento(), novo = elemento();
  const coluna = colunaDaGrade("2099-07-16", 0, 960);
  const bloco = elemento(["[data-abrir-dialogo]"]);
  bloco.attrs["data-abrir-dialogo"] = "dlg-ev-7";
  bloco.closest = (sel) => (sel === "[data-abrir-dialogo]" ? bloco : sel === "[data-agendar]" ? coluna : null);
  const { clicar } = carregar({ ids: { "dlg-ev-7": detalhes, "dlg-agendar": novo, d: elemento(), h: elemento() } });
  clicar({ target: bloco, clientY: 300, preventDefault() {} });
  assert.deepStrictEqual(detalhes.chamadas, ["showModal"]);
  assert.deepStrictEqual(novo.chamadas, []);
});

teste("sem a janela de agendar na página, o clique na grade não faz nada", () => {
  const { clicar } = carregar();
  clicar({ target: colunaDaGrade("2099-07-16", 0, 960), clientY: 300, preventDefault() {} });
});

teste("inserirTexto: põe a marcação no cursor ou no lugar da seleção", () => {
  const { EL } = carregar();
  // O objeto vem de dentro do "navegador de mentira" (outro contexto): copia para comparar só o conteúdo.
  const inserir = (...a) => ({ ...EL.inserirTexto(...a) });
  assert.deepStrictEqual(inserir("Eu, , autorizo.", 4, 4, "[RESPONSAVEL]"), { valor: "Eu, [RESPONSAVEL], autorizo.", cursor: 17 });
  assert.deepStrictEqual(inserir("Nome: XXX.", 6, 9, "[PACIENTE]"), { valor: "Nome: [PACIENTE].", cursor: 16 });
  assert.deepStrictEqual(inserir("fim", undefined, undefined, "[DATA]"), { valor: "fim[DATA]", cursor: 9 });
  assert.deepStrictEqual(inserir("", 50, 99, "[DATA]"), { valor: "[DATA]", cursor: 6 });
});

teste("botão de marcação do banco de termos escreve no campo de texto", () => {
  const campo = elemento([], { value: "Eu, , autorizo.", selectionStart: 4, selectionEnd: 4,
    focus() { this.chamadas.push("focus"); }, setSelectionRange(a, b) { this.chamadas.push("sel " + a + "-" + b); } });
  const botao = elemento(["[data-inserir-marcador]"]);
  botao.attrs = { "data-inserir-marcador": "[RESPONSAVEL]", "data-campo": "texto" };
  const { clicar } = carregar({ ids: { texto: campo } });
  clicar({ target: botao, preventDefault() {} });
  assert.strictEqual(campo.value, "Eu, [RESPONSAVEL], autorizo.");
  assert.deepStrictEqual(campo.chamadas, ["focus", "sel 17-17"]);
});

teste("passouDoLimite: só bloqueia depois do limite inteiro, e limite zero desliga", () => {
  const { EL } = carregar();
  assert.strictEqual(EL.passouDoLimite(0, 899999, 900), false);
  assert.strictEqual(EL.passouDoLimite(0, 900000, 900), true);
  assert.strictEqual(EL.passouDoLimite(0, 99999999, 0), false);
});

function paginaLogada(relogio) {
  const corpo = elemento();
  corpo.attrs["data-inatividade"] = "900";
  return carregar({ corpo, relogio });
}

teste("15 minutos parado: a tela vai para o bloqueio e lembra a tela de onde saiu", () => {
  const relogio = { t: 1000000 };
  const { intervalos, janela } = paginaLogada(relogio);
  const verificar = intervalos.find((i) => i.ms === 10000);
  assert.ok(verificar);
  relogio.t += 14 * 60 * 1000;
  verificar.fn();
  assert.strictEqual(janela.location.destino, null);
  relogio.t += 60 * 1000;
  verificar.fn();
  assert.strictEqual(janela.location.destino, "/bloquear?voltar=%2Fpaciente%2F7%3Faba%3Devolucoes");
});

teste("quem está digitando não é bloqueado e o servidor é avisado no máximo 1 vez por minuto", () => {
  const relogio = { t: 1000000 };
  const { intervalos, janela, ouvintes, pedidos } = paginaLogada(relogio);
  const verificar = intervalos.find((i) => i.ms === 10000);
  for (let minuto = 1; minuto <= 30; minuto += 1) {
    relogio.t += 30 * 1000; ouvintes.keydown({});
    relogio.t += 30 * 1000; ouvintes.keydown({});
    verificar.fn();
  }
  assert.strictEqual(janela.location.destino, null);
  assert.strictEqual(pedidos.length, 30);
  assert.ok(pedidos.every((u) => u === "/sessao/ativa"));
});

teste("página sem a marca de inatividade (tela de entrada) não bloqueia nem avisa o servidor", () => {
  const { intervalos, ouvintes } = carregar({ corpo: elemento() });
  assert.strictEqual(intervalos.length, 0);
  assert.strictEqual(ouvintes.keydown, undefined);
});

console.log("\n" + total + " testes de JavaScript passaram");
