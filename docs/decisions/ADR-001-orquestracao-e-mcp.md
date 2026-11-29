# ADR-001: Orquestração — funções simples na Fase 1; MCP sob prova de conceito

- **Data:** 23 de novembro de 2026 (atualizado na Fase 0 da v4.0)
- **Status:** Aceito
- **Substitui:** ADR-001 anterior de mesma data ("Orquestração e MCP — funções simples na Fase 1; LangGraph, Hermes Agent e MCP sob prova de conceito"), atualizado para atender à seção 6.1 e à seção 17 da Especificação Mestra v4.0 (`GEMINI.md`).

## 1. Contexto e problema

A v3.0 previa orquestração com LangGraph e, depois, Hermes Agent como runtime externo conversacional, com AthenAI como servidor MCP. A v4.0 congelou a filosofia: **nenhum framework de agentes na Fase 1** — use funções e máquinas de estado simples — e mandou avaliar LangGraph, Hermes Agent, MCP e alternativas no ADR-001 **por prova de conceito, com critérios mensuráveis** (consumo de RAM, complexidade, ganho real).

Evidência observada (medição em 23/11/2026, máquina alvo Intel i5-1235U, 8 GB):

- RAM: 7,5 GiB totais, ~1,6 GiB disponíveis; zram de 4,5 GiB com **100% usado** e swapfile com 1,5/2 GiB usados — a máquina já opera sob pressão de memória.
- Postgres e Docker não instalados; nenhum processo de runtime agêntico existe hoje.
- Não existe nenhum código de orquestração no repositório — a decisão é barata de reverter.

Riscos do caminho agêntico desde o início: acoplamento a ferramenta de terceiros, queima de cotas de API em loops conversacionais, perda de controle de dados e consumo de RAM que compromete a estabilidade (seção 6.3).

## 2. Alternativas consideradas

1. **Funções e máquinas de estado simples em Python** (a mais simples) — orquestração implícita no código de negócio; sem dependência adicional.
2. **LangGraph** — grafo de agentes explícito; adiciona dependência pesada e abstração sem uso medido na Fase 1.
3. **Hermes Agent como runtime externo (cliente MCP)** — reaproveita mensageria/agendamento; risco de lock-in e de RAM duplicada.
4. **Servidor MCP no Core desde já** — antecipa infraestrutura antes de o Core ser útil (anti-padrão: "para o futuro", seção 3.6).

## 3. Decisão

**Fase 1 (e até prova em contrário): alternativa 1.** Nenhum framework de agentes, nenhum servidor MCP, nenhum runtime externo. O Core funciona como processo único (monólito modular, seção 4.6).

- **LangGraph e Hermes Agent:** só entram se uma prova de conceito (plano abaixo) demonstrar ganho real. Adoptar sem PoC proibido (seção 6.1).
- **MCP:** expor funcionalidades do Core via MCP **depois que o Core for útil sem isso** (seção 6.1). Antes disso, servidor MCP vai para o backlog congelado.
- **Mensageria:** alertas por Telegram via script simples (bot API) na Fase 1 — sem runtime conversacional.

## 4. Plano de prova de conceito (quando aplicável, pós-Fase 1)

Critérios mensuráveis e limiares:

| Critério | Limiar para adoção |
|---|---|
| RAM do stack completo | < 60% dos 8 GB medidos em carga real (seção 6.1) |
| Complexidade | dependências novas justificadas; código de orquestração < 20% do total |
| Ganho real | funcionalidade desbloqueada que custaria ≥ 2 dias construindo do zero |
| Soberania | Core 100% operacional com o runtime externo desligado |

Etapas: (1) instalação isolada; (2) provedores/cotas medidos; (3) 3 ferramentas MCP mínimas (`consultar_perfil`, `listar_oportunidades`, `analisar_edital`); (4) comunicação estruturada; (5) contenção e permissões mínimas (seção 12.1); (6) auditoria de RAM/CPU no host; (7) teste de soberania (desligar o runtime e verificar o Core operacional).

## 5. Justificativa, consequências e custo de reverter

- **Justificativa:** a Fase 1 é Contest Intelligence (regras determinísticas, banco, extração de edital) — nada nisso exige agentes; o time-box é 3 semanas (seção 3.3) e a RAM está no limite.
- **Consequências positivas:** sem lock-in, sem queima de cotas em loops, entregas menores e testáveis, Core autônomo desde o primeiro dia.
- **Consequências negativas:** não haverá interface conversacional/Telegram "inteligente" na Fase 1 (apenas alertas); mensageria conversacional fica para depois (seção 6.1).
- **Custo de reverter:** nenhum no momento (não há código de orquestração). Se a PoC falhar, descartar a alternativa custa apenas o tempo da PoC.
