# Dados do Launcher

Robô que monta, todo dia, o arquivo que as TV boxes baixam (filmes, séries, temas, rankings, atores e cinema).

- **Quando roda:** todo dia por volta das 5h (horário de Brasília), sozinho. Para rodar na hora: aba **Actions** > **Arquivo do dia** > **Run workflow**.
- **Onde fica o arquivo:** `https://tv0station.github.io/launcher-dados/conteudo.json`
- **Resumo do dia:** `https://tv0station.github.io/launcher-dados/relatorio.txt`
- **Chave do TMDB:** fica escondida em Settings > Secrets and variables > Actions, com o nome `TMDB_TOKEN`. Nunca coloque a chave nos arquivos.

## O que dá para mudar sem programar

Tudo fica na pasta `robo/config`:

| Arquivo | O que tem |
| --- | --- |
| `temas.json` | Os 46 temas, os grupos, as cores e o que o robô procura em cada tema |
| `adm.json` | As Sugestões do ADM (filmes e séries) |
| `atores.json` | A lista de atores e atrizes |
| `fontes.json` | Os rankings do JustWatch que o robô lê |
| `regras.json` | Regra de 1980, quantidade de títulos por lista etc. |

Este produto usa a API do TMDB, mas não é endossado nem certificado pelo TMDB.
