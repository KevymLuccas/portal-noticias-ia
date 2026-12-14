# Portal de Notícias IA

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/) ![Testes](https://img.shields.io/badge/testes-169%20passando-2ea44f) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

**Um portal de notícias que roda sozinho.** Você escolhe as categorias e os feeds, coloca a chave de uma IA
(Gemini, ChatGPT, Claude ou Muse) e conecta suas redes sociais. A partir daí, a cada ciclo o sistema coleta as
notícias, escreve **matérias originais em português** citando a fonte, gera as capas, publica um **site
estático** rápido e posta nas redes.

Funciona **100% offline no modo demo** (sem chave e sem custo) para você ver tudo antes de ligar a IA de verdade.

<p align="center">
  <img src="docs/home.png" alt="Capa do jornal fictício Gazeta Austral, gerado no modo demo" width="49%">
  <img src="docs/artigo.png" alt="Página de matéria com rótulo de IA e link para a reportagem original" width="49%">
</p>

O demo publica a **Gazeta Austral**, um jornal fictício (não existe; o nome, o slogan e as cores ficam em
`[site]` e `[[categorias]]` no `config.toml`). O layout segue o de um jornal digital: papel claro, manchetes em
serifa, apoio em sans discreta, fios de 1px, grade de colunas com manchete dominante e chapéus em versalete.

<p align="center">
  <img src="docs/capas.png" alt="Capas tipográficas geradas: card 1080x1350 e dois cards 1200x630" width="80%">
</p>

## O que ele faz

- **Coleta** feeds RSS/Atom por categoria (já vem com feeds públicos reais configurados) e descarta repetidos
  por URL normalizada e por **similaridade de título**. Todo o estado fica num SQLite local.
- **Redação com IA**: título, subtítulo, corpo em Markdown (3 a 6 parágrafos), tags, categoria e legenda para
  redes com hashtags. A IA recebe o resumo do feed e, **quando o `robots.txt` permite**, o texto principal da
  página original.
- **Anti-cópia**: a matéria é rejeitada (e reescrita) se repetir mais de **25 palavras seguidas** da fonte.
- **Transparência**: toda matéria cita e linka a fonte e traz o rótulo
  _"Texto produzido com auxílio de IA a partir de &lt;fonte&gt;"_ — no site, no RSS e na legenda das redes.
- **Capas tipográficas geradas localmente** com Pillow: 1080x1350 (feed do Instagram/Facebook) e 1200x630
  (Open Graph), com bloco de cor sólida da editoria, chapéu, manchete em serifa e crédito. Nenhuma imagem de
  terceiros é baixada, então não há problema de direito autoral. As fontes (Source Serif 4 e Libre Franklin,
  licença OFL) vêm junto do pacote.
- **Site estático** com Jinja2: home, páginas por categoria (com paginação), matérias, busca local, `rss.xml`,
  `sitemap.xml`, `robots.txt`, Open Graph/Twitter Cards e **JSON-LD `NewsArticle`**. Modo claro (padrão) e
  noturno, responsivo, com imagens _lazy_ e nota "Como produzimos" em cada matéria.
- **Redes sociais**: [AutomaFantt](https://automafantt.com.br) (Instagram, Facebook, TikTok e outras com uma
  chave só), **Meta Graph API** direta (Facebook + Instagram) ou **webhook** genérico (Zapier, Make, n8n...).
- **Custos sob controle**: limite diário de matérias, de tokens e de custo em dólar, retentativas com _backoff_
  e modo `--simular` (dry-run) que não gasta nada.

## Como funciona

```mermaid
flowchart LR
    A[Feeds RSS/Atom<br/>por categoria] --> B[Coleta<br/>dedupe URL + título]
    B --> C[(SQLite)]
    C --> D[Redação IA<br/>Gemini · ChatGPT · Claude · Muse]
    D -->|cópia > 25 palavras| D
    D --> E[Capas<br/>1080x1350 e 1200x630]
    E --> F[Site estático<br/>HTML · RSS · sitemap · busca]
    F --> G[Publicação<br/>pasta · rsync · FTP]
    F --> H[Redes sociais<br/>AutomaFantt · Meta · webhook]
```

Cada execução de `portal-ia rodar` passa por todas as etapas. `portal-ia agendar --a-cada 60` repete o ciclo
a cada hora.

## Início rápido (5 minutos)

Requer Python 3.10 ou superior.

**1. Instale e rode o demo** (offline, sem chave):

```bash
git clone https://github.com/KevymLuccas/portal-noticias-ia
cd portal-noticias-ia
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -e .
portal-ia rodar --config config.demo.toml
```

```text
== Portal de Notícias IA ==
Coleta: 18 novo(s) (tecnologia: 6, economia: 6, ciencia: 6); 0 duplicado(s)
Matérias escritas: 18
Site: 25 página(s) em .../portal-noticias-ia/public
```

Abra `public/index.html` no navegador. O modo demo usa feeds de exemplo em [`examples/feeds`](examples/feeds)
e um redator de mentira que monta textos a partir do resumo — serve para ver o fluxo, o site e as capas.

**2. Teste com notícias reais, ainda sem gastar nada:**

```bash
portal-ia rodar --simular
```

O `config.toml` já vem com feeds públicos de verdade (g1, Canaltech, Agência Brasil, BBC, FAPESP, NASA...).
Com `--simular`, nada é cobrado, publicado ou postado; tudo vai para `data/simulacao/`.

**3. Ligue a IA.** Instale o extra do provedor, copie `.env.example` para `.env`, coloque a chave e troque o
provedor no `config.toml`:

```bash
pip install -e ".[gemini]"        # ou [openai], [anthropic], [muse] — ou [todos]
cp .env.example .env              # Windows: copy .env.example .env
```

```toml
[ia]
provedor = "gemini"
```

```bash
portal-ia verificar     # confere config, chaves e redes
portal-ia rodar         # ciclo completo
```

Para começar um projeto do zero em outra pasta: `portal-ia iniciar` cria um `config.toml` e um `.env.example`.

## IAs suportadas

| Provedor | `[ia].provedor` | Modelo padrão | Chave no `.env` | Extra do pip |
| --- | --- | --- | --- | --- |
| Demo (offline) | `demo` | `demo-1` | — | — |
| Google Gemini | `gemini` | `gemini-3.8-flash` | `GEMINI_API_KEY` (ou `GOOGLE_API_KEY`) | `[gemini]` |
| OpenAI ChatGPT | `openai` | `gpt-6.2-sol` | `OPENAI_API_KEY` | `[openai]` |
| Anthropic Claude | `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | `[anthropic]` |
| Meta Muse | `muse` | `muse-spark-1.3` | `MUSE_API_KEY` (ou `MODEL_API_KEY`) | `[muse]` |

O modelo é configurável em `[ia].modelo` (ou por provedor em `[ia.modelos]`). Para o teto de custo funcionar,
informe o preço do seu modelo em `preco_entrada_por_milhao` e `preco_saida_por_milhao` (US$ por milhão de
tokens). O OpenAI usa a Responses API; o Gemini usa o SDK `google-genai`; o Claude usa a Messages API.
`[ia].base_url` permite apontar o provedor `openai` para qualquer serviço compatível.

## Postagem automática com AutomaFantt

O jeito mais simples de postar em várias redes é o [AutomaFantt](https://automafantt.com.br): você conecta
Instagram, Facebook e outras redes uma vez no painel, e o portal usa **uma única chave de API** para postar
a capa 1080x1350 com a legenda e o link da matéria.

1. Crie sua conta em [automafantt.com.br](https://automafantt.com.br) e **conecte suas redes** no painel.
2. Gere uma **chave de API** e coloque no `.env`:

   ```bash
   AUTOMAFANTT_API_KEY=sua-chave-aqui
   ```

3. Liste as contas conectadas e copie os IDs:

   ```bash
   portal-ia contas
   ```

   ```text
   ID                           Rede         Nome
   acc_ig_1                     instagram    portal.ia
   acc_fb_2                     facebook     Portal IA

   Cole no config.toml:
   [redes]
   ativas = ["automafantt"]

   [redes.automafantt]
   account_ids = ["acc_ig_1", "acc_fb_2"]
   ```

4. Cole os IDs no `config.toml`. Pronto: cada `portal-ia rodar` posta as matérias novas.

Quer espalhar os posts ao longo do dia em vez de publicar tudo de uma vez? Use
`espacamento_minutos = 30` em `[redes]` e os posts seguintes são **agendados** a cada 30 minutos.

Antes de postar, o portal consulta `GET /verify`; se a conta ainda não puder publicar (`canPublish: false`),
as postagens são puladas com um aviso no log e tentadas de novo na próxima execução.

<details>
<summary>Detalhes da integração (API v1)</summary>

| Passo | Chamada |
| --- | --- |
| Verificar a chave | `GET /api/v1/verify` → `canPublish` |
| Listar contas | `GET /api/v1/accounts` → `{accounts: [...]}` |
| Pedir URL de upload | `POST /api/v1/media/upload-url` `{filename, contentType, size}` → `{mediaId, uploadUrl}` |
| Enviar a imagem | `PUT uploadUrl` com os bytes e o mesmo `Content-Type` |
| Criar o post | `POST /api/v1/posts` `{mediaId, accountIds, type: "normal", caption, title, description, tags, scheduledAt?}` → `201 {ok: true, posts}` |

Autenticação por `Authorization: Bearer <AUTOMAFANTT_API_KEY>`. Erros vêm no campo `error`. O código está em
[`src/portal_noticias_ia/redes/automafantt.py`](src/portal_noticias_ia/redes/automafantt.py).

</details>

## Meta: Facebook, Instagram e o Muse

**Postar direto pela Graph API** (`ativas = ["meta"]`): publica a foto na Página do Facebook
(`/{page-id}/photos`) e no Instagram profissional pelo fluxo oficial de
[content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/)
(`/{ig-user-id}/media` → aguarda `FINISHED` → `/media_publish`), marcando o post como gerado por IA
(`is_ai_generated`, desligável em `marcar_ia`). Você precisa de um app na Meta, de um token de longa duração
da Página em `META_ACCESS_TOKEN` (permissões `pages_manage_posts`, `instagram_basic`,
`instagram_content_publish`) e dos IDs em `[redes.meta]`. O Instagram exige a imagem em **URL pública JPEG**:
por isso o site precisa estar publicado (com `[site].url` correto) antes da postagem — o portal já publica o site
antes de ir para as redes.

**E o Muse?** O que encontramos (dezembro de 2026):

- O **Muse Spark** é o modelo da Meta Superintelligence Labs, anunciado em 8 de abril de 2026
  ([anúncio](https://about.fb.com/br/news/2026/04/apresentamos-o-muse-spark-o-primeiro-modelo-do-msl-desenvolvido-para-priorizar-as-pessoas/)).
- Para desenvolvedores, ele está na **Meta Model API** ([documentação](https://dev.meta.ai/docs),
  [produto](https://dev.meta.ai/products/meta-model-api/)): endpoint `https://api.meta.ai/v1`, chave Bearer e
  compatível com o SDK da OpenAI ([chat completions](https://dev.meta.ai/docs/protocols/chat-completions)).
  Modelos como `muse-spark-1.3`.
- O acesso à API está em **prévia pública para desenvolvedores dos EUA**
  ([blog](https://dev.meta.ai/resources/blog/build-with-muse-spark/)); o Brasil **ainda não aparece** na
  [lista de países suportados](https://dev.meta.ai/help/accounts-and-login/supported-countries).
- O **agente pessoal Muse** chegou ao Brasil em 3 de dezembro de 2026
  ([anúncio](https://about.fb.com/br/news/2026/12/muse-o-agente-pessoal-de-ia-da-meta-chega-ao-brasil/)),
  mas é um produto para o usuário final: **não existe API para publicar no Facebook/Instagram "pelo Muse"**.

Por isso o portal trata o Muse como **mais uma IA de redação** (`provedor = "muse"`, para quem tiver acesso à
Meta Model API) e faz a **publicação nas redes da Meta pela Graph API** ou pelo AutomaFantt.

**Webhook** (`ativas = ["webhook"]`): envia cada matéria como JSON (`titulo`, `url`, `legenda`,
`imagem_social_url`, `fonte`, `rotulo_ia`...) para `[redes.webhook].url`, com `Authorization: Bearer
$WEBHOOK_TOKEN` se definido. Útil para Zapier, Make, n8n ou um backend próprio.

## Publicando o site

O site gerado em `public/` usa links relativos: funciona na raiz de um domínio, em subpasta e até aberto direto
do disco. Opções:

| Onde | Como |
| --- | --- |
| Servidor próprio (VPS) | `[publicacao] destino = "rsync"` e `rsync_destino = "usuario@servidor:/var/www/portal/"` |
| Hospedagem com FTP | `destino = "ftp"`, `ftp_host`, `ftp_usuario` e a senha em `FTP_SENHA` (FTPS por padrão) |
| Pasta local / servidor web na mesma máquina | `destino = "pasta"` e `pasta = "/var/www/portal"` |
| Docker | `docker compose up -d` (worker + nginx, veja abaixo) |
| Netlify, Cloudflare Pages, GitHub Pages | Publique o conteúdo de `public/` (upload da pasta ou um branch só com ela) |

`portal-ia publicar` envia o site sem rodar o resto do ciclo. Lembre de ajustar `[site].url` para o endereço
final: ele é usado no canonical, RSS, sitemap, Open Graph e links das redes.

### Docker

```bash
cp .env.example .env          # preencha as chaves que for usar
docker compose up -d --build  # worker roda a cada 60 min; nginx serve o site
```

O site fica em <http://localhost:8080>. O `config.toml` da pasta é montado no container (edite e ele é relido no
próximo ciclo); banco, capas e site ficam em volumes do Docker. Arquivos: [`Dockerfile`](Dockerfile),
[`docker-compose.yml`](docker-compose.yml) e [`deploy/nginx.conf`](deploy/nginx.conf).

### Agendamento sem Docker

O próprio portal tem um laço: `portal-ia agendar --a-cada 60`. Se preferir o cron (Linux/macOS):

```cron
# a cada hora, no minuto 5
5 * * * * cd /opt/portal-noticias-ia && .venv/bin/portal-ia rodar >> data/cron.log 2>&1
```

No Windows, use o Agendador de Tarefas chamando `.venv\Scripts\portal-ia.exe rodar` com "Iniciar em" apontando
para a pasta do projeto.

## Comandos

| Comando | O que faz |
| --- | --- |
| `portal-ia iniciar` | Cria `config.toml` e `.env.example` na pasta atual |
| `portal-ia rodar` | Ciclo completo: coleta → IA → capas → site → publicação → redes |
| `portal-ia agendar --a-cada 60` | Repete o ciclo a cada N minutos (erros de um ciclo não derrubam o laço) |
| `portal-ia coletar` | Só coleta e mostra quantas notícias cada categoria trouxe |
| `portal-ia site` | Só regera o site com as matérias já salvas |
| `portal-ia publicar` | Só envia `public/` para o destino configurado |
| `portal-ia contas` | Lista as redes conectadas no AutomaFantt |
| `portal-ia verificar` | Confere config, chaves e redes |
| `portal-ia status` | Itens coletados, matérias e uso de IA do dia |

Opções de `rodar` e `agendar`: `-c/--config`, `--simular`, `--max N`, `--sem-redes`, `--sem-publicar`, `-v`.

## Segurança e custos

- **Chaves só no ambiente ou no `.env`** (que está no `.gitignore`). O `config.toml` nunca guarda segredos e o
  `.env.example` vem com tudo vazio.
- O log passa por um filtro que **mascara chaves e tokens**; as chaves nunca são impressas.
- **Limites diários** em `[limites]`: `artigos_por_dia`, `tokens_por_dia` e `custo_maximo_dia_usd`. Ao atingir
  um deles, o ciclo para de escrever e retoma no dia seguinte.
- **Retentativas com _backoff_** em falhas temporárias (HTTP 429/5xx e erros de rede) da coleta, da IA e das redes.
- **`--simular`**: usa o redator demo, grava em `data/simulacao/` e não publica nem posta.

## Uso responsável

Este projeto automatiza a escrita, não a responsabilidade editorial. Algumas regras já vêm embutidas, e
recomendamos mantê-las:

- **Cite sempre a fonte.** Cada matéria linka o original; o portal não republica texto de terceiros e rejeita
  saídas que copiem trechos longos.
- **Rotule o conteúdo de IA.** O rótulo aparece no site, no RSS, nas legendas e (na Meta) no campo
  `is_ai_generated`.
- **Respeite os sites de origem.** A leitura da página original segue o `robots.txt` e se identifica com o
  User-Agent `PortalNoticiasIA/1.0 (+https://github.com/KevymLuccas/portal-noticias-ia)`. Prefira feeds que
  permitam reuso e confira os termos de cada veículo.
- **Revise o que importa.** IA erra: para temas sensíveis (saúde, eleições, tragédias), considere revisão humana
  antes de publicar e mantenha uma página de correções (`[site].politica_url`).
- **Não faça spam.** Use `max_por_execucao` e `espacamento_minutos` para manter um ritmo razoável nas redes.

## Referência do `config.toml`

| Seção | Chave | Padrão | Descrição |
| --- | --- | --- | --- |
| `[site]` | `nome`, `slogan`, `descricao` | `Gazeta Austral` (fictício) | Identidade do jornal: troque pelo seu |
| | `url` | `https://exemplo.com.br` | Endereço público (canonical, RSS, sitemap, redes) |
| | `saida` / `dados` | `public` / `data` | Pasta do site gerado / banco e imagens |
| | `fuso` | `America/Sao_Paulo` | Fuso usado nas datas e no "dia" dos limites |
| | `itens_por_pagina` | `24` | Matérias por página de categoria |
| | `cor_destaque`, `autor`, `fonte_ttf`, `politica_url` | — | Cor de destaque, assinatura, fonte da manchete das capas e página de correções |
| `[ia]` | `provedor` | `demo` | `demo`, `gemini`, `openai`, `anthropic` ou `muse` |
| | `modelo` | `""` | Vazio = padrão do provedor (ou `[ia.modelos]`) |
| | `temperatura`, `max_tokens_saida` | `0.6`, `1800` | Parâmetros de geração |
| | `preco_entrada_por_milhao`, `preco_saida_por_milhao` | `0` | Preço do modelo em US$ (para o teto de custo) |
| | `base_url`, `timeout_segundos` | `""`, `90` | Endpoint alternativo e timeout |
| `[redacao]` | `artigos_por_execucao` | `5` | Matérias por ciclo (alternando categorias) |
| | `max_palavras_copiadas` | `25` | Acima disso a matéria é rejeitada |
| | `buscar_texto_completo` | `true` | Lê a página original quando o `robots.txt` permite |
| | `tentativas`, `min_paragrafos`, `max_paragrafos` | `2`, `3`, `6` | Validação da saída da IA |
| `[limites]` | `artigos_por_dia`, `tokens_por_dia`, `custo_maximo_dia_usd` | `30`, `300000`, `3.0` | Tetos diários |
| `[coleta]` | `max_itens_por_feed`, `idade_maxima_horas` | `15`, `48` | `0` em idade = sem limite |
| | `similaridade_titulo` | `0.82` | Títulos acima disso contam como duplicados |
| | `respeitar_robots`, `user_agent`, `timeout_segundos` | `true`, ..., `20` | Comportamento do robô |
| `[[categorias]]` | `nome`, `cor`, `descricao`, `feeds` | — | `feeds` aceita `{url, nome}` ou só a URL |
| `[redes]` | `ativas` | `[]` | `automafantt`, `meta`, `webhook` |
| | `espacamento_minutos` | `0` | Agenda os posts espaçados |
| | `incluir_link`, `max_por_execucao` | `true`, `10` | Link na legenda e limite por ciclo |
| `[redes.automafantt]` | `account_ids`, `base_url` | `[]` | IDs vindos de `portal-ia contas` |
| `[redes.meta]` | `facebook_page_id`, `instagram_user_id`, `graph_versao`, `marcar_ia` | `v26.0` | Graph API |
| `[redes.webhook]` | `url`, `headers` | — | Destino do JSON |
| `[publicacao]` | `destino` | `""` | `""`, `pasta`, `rsync` ou `ftp` |
| | `pasta`, `rsync_destino`, `rsync_opcoes`, `ftp_host`, `ftp_usuario`, `ftp_diretorio`, `ftp_tls` | — | Opções de cada destino |

Variáveis de ambiente: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `MUSE_API_KEY`,
`AUTOMAFANTT_API_KEY`, `META_ACCESS_TOKEN`, `WEBHOOK_TOKEN`, `FTP_SENHA` e `PORTAL_IA_CONFIG` (caminho do
config). O `.env` é lido da pasta do `config.toml`.

## Testes

```bash
pip install -e ".[dev]"
pytest              # 169 testes, sem acesso à rede
pytest -m rede      # opcional: busca os feeds reais do config.toml
```

A suíte roda **sem internet**: feeds de fixture em XML, IAs falsas e as APIs (AutomaFantt, Meta, webhook)
simuladas com `httpx.MockTransport`. Ela cobre deduplicação, rejeição de cópia, limites de custo, os fluxos de
upload/post do AutomaFantt (incluindo erros 400/401 e `canPublish=false`) e valida o site gerado de ponta a ponta:
todas as páginas passam no parser estrito do `html5lib`, `rss.xml` e `sitemap.xml` são XML válidos, cada matéria
tem JSON-LD `NewsArticle` completo e **todos os links internos apontam para arquivos que existem**. O mesmo
validador pode ser usado em qualquer build:

```bash
python tests/validacao_site.py public https://exemplo.com.br
```

## Limitações

- O redator `demo` não traduz nem reescreve de verdade: é só para testar o fluxo. Notícias de feeds em inglês
  só viram texto em português com uma IA real.
- A extração do texto da página original é simples (parágrafos do HTML). Instale o extra `[extracao]`
  (trafilatura) para resultados melhores em sites complexos; páginas que dependem de JavaScript não são lidas.
- O Instagram pela Graph API exige o site publicado numa URL pública (a imagem é buscada pela Meta).
- O teto de custo depende dos preços que você informar no config; tokens são os reportados pelo provedor.
- O Muse só funciona para quem tem acesso à Meta Model API (hoje, prévia nos EUA).
- O site é regerado por completo a cada ciclo — ótimo até alguns milhares de matérias; acima disso, considere
  um gerador incremental.

## Autor

Feito por [Kevym Luccas](https://www.linkedin.com/in/kevymluccas) · [Fantom Tecnologias](https://fantomtecnologias.com.br)

## Licença

[MIT](LICENSE)
