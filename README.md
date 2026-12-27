# AmpSim — o canivete suíço de som para comunidades

**Amplificador de guitarra e baixo, pads de louvor, pianos, órgãos e bateria nos pads — tudo
gratuito, rodando no computador que você já tem.**

## ⬇️ [Baixar o AmpSim para Windows (instalador)](https://github.com/MarcelinoJunior/ampsim/releases/latest/download/AmpSim-Setup.exe)

O link acima baixa **sempre a versão mais nova**. Abra o arquivo **AmpSim-Setup.exe** e siga os
passos: não precisa instalar Python nem mais nada. Se o Windows mostrar *"O Windows protegeu o
computador"*, clique em **Mais informações → Executar assim mesmo** (o instalador é gratuito e
não tem certificado pago). Depois de instalado, o AmpSim se atualiza sozinho.

> 🐧📱 **Em breve:** versão para **Linux** e para **smartphone**.

### ✨ Novidades da versão 1.9.3

- 🎹 **Pad contínuo no controlador MIDI**: cada **tom** (C, C#, D…) e cada **timbre** do pad contínuo pode ir num botão ou
  pad do seu controlador. **Botão direito** no tom ou no timbre → **Mapear controle físico…** e aperte o botão. Vale na
  Pad/Piano, no Palco e na barra de baixo; o botão mapeado ganha um ponto verde.

### ✨ Novidades da versão 1.9.2

- 🔌 **Desativado** nos canais da Guitarra, do Baixo e do Vocal (**⚙ Áudio**): numa placa de uma entrada só, escolha
  **Entrada 1** no instrumento plugado e **Desativado** nos outros. Escolher uma entrada numa trilha desativada liga a
  trilha de novo.
- 🔄 **Atualização sem ficar para trás**: além de conferir ao ligar o PC e ao abrir, o AmpSim aberto confere de novo a
  cada 6 horas. Achou versão nova, baixa sozinho e mostra **Reiniciar para atualizar** na barra de cima.

### ✨ Novidades da versão 1.9.1

- 🎚️ **Mesa na aba Palco**: faders verticais para **Guitarra, Baixo, Vocal, Pad e Pads**, com **Ganho**, **Comp**,
  **FX**, mudo e medidor em cada um, e depois **uma faixa por par de saídas da interface**.
- ⚙️ **Qual entrada é qual**: a engrenagem de cada trilha escolhe a **entrada da interface** que ela ouve (Entrada 1,
  2…, 1+2 ou desligada); a das saídas escolhe o que sai ali (**Master** ou só o **click** para o fone).
- ⚡ A aba Palco ficou mais leve para desenhar (as faixas com o som passando gastam menos tempo da tela).

### ✨ Novidades da versão 1.9

- 🎤 **Aba Palco (F5)**: para quem toca **guitarra ou baixo e dispara pads e pad contínuo** pelo controlador, tudo numa
  tela só, com **trilhas como no REAPER**: uma por **entrada da interface** (escolha o que está plugado: guitarra/violão,
  baixo ou vocal), depois o **Pad contínuo**, os **Pads** e o **Master**, cada uma com **M**, **S** (solo), **FX**,
  volume, pan, **medidor de entrada e de saída** e a faixa com o som passando. Mais os **12 tons do pad contínuo**, os
  **8 pads**, o **Compressor da saída ao vivo** e o **RTA**. Veja [Aba Palco](#aba-palco).
- 🎚️ **Pad contínuo e Pads com canal próprio**: **EQ** e até **4 plugins VST3** só para cada um (botão **FX** na mesa do
  Palco), antes do Master.
- 🔌 **Interfaces baratas**: com **Guitar Link** (uma entrada) o baixo e a guitarra ouvem a Entrada 1 sozinhos; com
  mesinhas tipo **Q-12** dá para escolher **Entradas 1+2**. Medidores das entradas da placa com **CLIP** e um assistente
  (**Interface USB simples…**) com canal, ganho, driver e as armadilhas de cada uma.
- 🎹 **Teclas do controlador**: podem **tocar o piano**, **escolher o tom do pad contínuo** (qualquer Dó toca o pad em
  Dó) ou **não tocar nada** (só pads e botões).
- 🎸 **Afinador**: para **guitarra, violão, baixo de 4 ou 5 cordas, ukulele** ou **cromático**. Um botão **Afinador** em
  cada trilha abre a janela com a nota grande, o ponteiro em cents, as cordas e o que fazer na tarraxa (**Apertar** ou
  **Afrouxar**). Tem afinações **½ tom** e **1 tom abaixo**, **Drop** e a **referência do Lá** (430 a 450 Hz), e funciona
  com a trilha desligada. Dá para pôr num pedal MIDI e abrir pelo celular.
- 🔇 **Sem som enquanto afina**: ligado de fábrica, como num pedal afinador. Fechou a janela, o som volta sozinho.
- 🎛️ **Trilha igual em Guitarra, Baixo e Vocal**: a coluna da direita agora segue o caminho do som, **Entrada**,
  **Processamento** e **Saída**, com os mesmos botões nas três abas. Guitarra e Baixo ganharam **Mudo** e **CLIP**, e a
  Vocal ganhou o canal **Gate / De-esser / Compressor**.
- 📊 **Equalizador e RTA em janela própria**: **⇱ Abrir em janela** leva o Equalizador da barra de baixo (ou o da aba
  Guitarra/Baixo) para uma janela independente, que dá para pôr em outro monitor, maximizar ou deixar sempre na frente;
  **⇲ Fixar embaixo** traz de volta. O AmpSim lembra como você deixou, e agora os analisadores abertos funcionam ao mesmo
  tempo.

### ✨ Novidades da versão 1.8

- 🎤 **Autotune ao vivo na Vocal**: corrige a afinação enquanto você canta, com só alguns milissegundos de atraso. Você
  escolhe o **tom da música** e a **escala**, deixa **sem tom** (vale qualquer nota) ou segue o **tom do pad**. Tem
  **Velocidade** (natural até o efeito robótico), **Quantidade** e **Tolerância**.
- 🎶 **Harmonia automática**: uma ou duas vozes geradas a partir da sua (terça, quinta, oitava…), nas notas certas do tom.
- 🎯 **Afinador na tela**: mostra a nota que está sendo cantada e quantos cents ela está fora, mesmo com o Autotune
  desligado, para quem quer só conferir.
- 🗣️ **Modo fala**: um botão (que dá para pôr num pedal MIDI) tira autotune, harmonia, dobra, delay e reverb para falar
  entre as músicas, sem perder os ajustes. Também está no celular.
- ★ **3 presets novos de voz**: *Afinação natural (culto)*, *Afinação forte (efeito)* e *Harmonia em terças*.
- 🔄 **Atualização ao ligar o computador**: o AmpSim confere se há versão nova ao ligar o PC, mesmo fechado, e
  pergunta se quer atualizar. A opção fica em **Atualizações**, na barra de baixo.
- ⬇️ **Download à vista**: ao abrir, a barra de cima mostra **Baixando… %** em vez de baixar em silêncio, e sem
  internet o AmpSim tenta de novo sozinho.
- 🪶 **Atualização leve**: a partir da 1.8, a maioria das atualizações baixa só o que mudou no AmpSim, em vez do
  instalador inteiro. Ele troca os arquivos ao reiniciar, confere se tudo funciona e, se algo der errado, volta
  sozinho para a versão anterior. O instalador completo só é usado quando as bibliotecas mudam.

### ✨ Novidades da versão 1.7

- 🎸 **Canal na trilha** (Guitarra e Baixo, à direita): **Gate, Ganho e Compressor** em knobs de painel, sempre à
  mão. São os mesmos ajustes dos pedais e do amplificador: mexer num lugar move o outro.
- 🎛️ **Timbres no estilo das pedaleiras**: 28 presets novos de guitarra (*Worship, Limpo, Country, Blues, Crunch,
  Rock, Lead, Metal*) e 11 de baixo, com **16 capturas novas de amps famosos** (JCM2000, JVM, AC15, Dirty Shirley,
  Magnatone, Splawn, Laney, 5150, 6505+, JSX, Engl Savage) e 5 modelos novos (Tweed 57, JC Clean, Flip-Top 15,
  Tweed Bass 59, Hi-Fi Bass).
- 🔊 **Todos os presets no mesmo volume**: as capturas vinham sem calibração (até 35 dB de diferença entre um limpo
  e um crunch). Agora trocar de preset não dá susto, e a captura escolhida na lista já entra nivelada.
- 📊 **Equalizador de Layers e Master com 8 bandas + 2 cortes**: prateleiras de frequência ajustável e 6 bandas de
  pico. O ponto sob o mouse mostra nome, Hz, dB e largura.
- ⚡ **RTA novo**: responde na hora nos médios e agudos (janela de ~43 ms em vez de ~170 ms), 30 quadros por segundo,
  graves sem degraus, linha de pico e leitura de frequência e nível sob o mouse.

### ✨ Novidades da versão 1.6

- 📊 **Aba Equalizador na barra de baixo** (curva + RTA, redimensionável pelo divisor de cima da barra): no
  topo você escolhe a **pista**: entradas (**Guitarra, Baixo, Vocal**) ou saídas (**Layer 1–4, Pad contínuo,
  Master**). Arraste os pontos direto na curva; o RTA mostra o som depois do EQ (e, se quiser, antes).
  Layers e Master ganharam um EQ novo; Guitarra, Baixo, Vocal e Pad usam o EQ que já tinham.
- 🎹 **Botão Resetar mapeamento** em **MIDI / Controlador**: apaga o mapeamento do controlador atual
  (pads, knobs, botões e os controles das abas e plugins) para mapear tudo de novo.
- 🐞 **Tecla que trocava o timbre** (ex.: o F3 no SMK-25): uma tecla apertada durante o assistente virava o
  botão PLAY/STOP. Agora o assistente desconfia de tecla e pede confirmação, a lista **Mapeamentos**
  mostra os botões e o **Monitor MIDI** diz o que cada nota faz (ex.: *botão STOP (Próximo timbre)*).

### ✨ Novidades da versão 1.5.1

- 🗜️ **Compressor da saída que funciona de verdade**: age antes do Master (o volume do Master não
  muda o quanto ele comprime); em 100% segura os picos (até ~25 dB no preset *Forte*) mantendo o
  volume, e o VU laranja do fader **Comp.** acende no PC e no celular. Botão **FX** embaixo dele:
  limiar, razão, ataque, release, joelho, compensação e presets *Suave / Segurar o pedal / Forte*.
- 🎚️ **Botão FX na mesa**: **L1–L4** e **Vocal** com a linha de baixo dividida em **M | FX**
  (efeitos e plugins de cada camada / da voz); **Delay, Drive e Reverb** com FX para tempo,
  repetições, tom, tamanho, brilho, largura…
- 🎹 **Teclado MIDI sempre à vista**: na barra de cima (verde = conectado), e o AmpSim **usa o
  teclado sozinho** ao abrir ou ao conectar, com aviso na tela. Se outro programa estiver usando o
  teclado, avisa e conecta assim que ele ficar livre. O AmpSim não abre duas vezes (o segundo
  clique só traz a janela para a frente).
- 📋 **Menus no canto esquerdo**: Arquivo · Exibir · Áudio · Ferramentas · Ajuda (saíram o botão
  Arquivo e o ☰ da direita).
- ⏱️ **Metrônomo**: CLICK com ▶/■ e mapeável num botão do controlador; o **BPM** mapeável num knob.
- 🎛️ **Pad contínuo** mais limpo: sem o botão Parar (clique de novo no tom para parar) e os
  ajustes (EQ e ambiente) dentro da caixa.

### ✨ Novidades da versão 1.5 (estável)

- 🎤 **Nova aba Vocal**: microfone com filtro de graves, noise gate, compressor vocal, EQ de voz,
  de-esser (suaviza o "S"), dobra, delay (no BPM ou em ms) e reverb, com 7 presets prontos
  (culto, adoração, ministração, pregação, backing vocal…). O microfone **nunca liga sozinho**.
- 🔌 **Plugins VST3 em todo lugar**: botão **FX** em cada camada (L1–L4), na Guitarra, no Baixo,
  na Vocal e no Master, com até **4 plugins em série** em cada um (liga/desliga, Mix, ordem).
  O **Dragonfly Reverb** (gratuito) já está em **Downloads: timbres e plugins**.
- 🎛️ **Controlador MIDI em todas as abas**: botão direito em qualquer knob ou chave da Guitarra,
  do Baixo e da Vocal → **Mapear controle físico…**; também dá para mapear liga/desliga, Mix e os
  **parâmetros internos dos plugins**. Funciona com qualquer aba aberta.
- 🪟 **Tela do seu jeito (como no OBS)**: menu **Exibir** para mostrar/esconder as subjanelas
  (Setlist, Banco de presets, Timbre, Pad contínuo, Instrumento / Layer, Faders…), arrastar,
  redimensionar, soltar em outra janela ou no **segundo monitor**, e **Travar subjanelas**.
  Cabe em notebook 1366×768.
- 📊 **Faders de mesa com VU dentro do trilho** (no PC e no celular): o Master acende com o som
  que sai, e o novo fader **Comp.** (de cima para baixo) mostra quanto está comprimindo nos picos.
- 📱 **Tela remota** com o modo **Vocal** e o VU do Master/Compressor.
- 🇧🇷 Todos os botões e mensagens em português.

| Pad/Piano | Guitarra |
|---|---|
| ![Pad/Piano com o controlador na tela](docs/img/pad-piano.png) | ![Guitarra: amplificador e pedais](docs/img/guitarra.png) |

**Tela remota no celular** (Pads, Faders, Timbre, Guitarra e Vocal — veja [como usar](#tela-remota-no-celular-ou-tablet-webserver)):

<p>
<img src="docs/img/remoto-pads.png" width="200" alt="Pads no celular">
<img src="docs/img/remoto-faders.png" width="200" alt="Faders no celular">
<img src="docs/img/remoto-timbre.png" width="200" alt="Timbres no celular">
<img src="docs/img/remoto-guitarra.png" width="200" alt="Guitarra no celular">
<img src="docs/img/remoto-vocal.png" width="200" alt="Vocal no celular">
</p>

O AmpSim nasceu para ajudar **igrejas, ministérios de louvor, projetos sociais, escolas de
música e bandas com orçamento apertado**. Em vez de pedaleiras, amplificadores, módulos de
som e assinaturas de bibliotecas caras, um notebook com uma placa de som simples (ou até a
entrada de microfone USB mais barata) e um teclado controlador de entrada já resolvem:

- 🎸 **Guitarra e baixo** com amplificadores inspirados nos clássicos, capturas de amplificadores
  reais (Neural Amp Modeler), gabinetes, pedais e efeitos.
- 🎹 **Pad/Piano**: pianos, Rhodes, órgãos com rotação (Leslie), cordas, pads espaciais com
  Shimmer, baixo pulsante no BPM — com **camada** e **divisão de teclado** (baixo na mão esquerda).
- 🥁 **Pads de bateria worship**: bumbos sub, caixas graves, palmas, chimbais, swells; e
  **pad contínuo** no tom da música (aquele "tapete" que segura o louvor).
- 🎛️ **Funciona com qualquer teclado MIDI**: mapeie knobs, faders e botões em segundos,
  vendo na tela qual controle físico você está mexendo.

Todos os timbres usados são **gratuitos e de licença livre**, e o AmpSim é **software livre
(GPL-3.0)**.

> **Os timbres são exemplos.** Os nomes e desenhos de amplificadores e teclados (Marshall,
> Fender, Yamaha, Roland…) são **homenagens** que indicam o *estilo* que inspirou a tela. **O som
> não é cópia nem amostra dos equipamentos originais.** Os sons foram criados pelo próprio AmpSim
> ou vêm de bancos gratuitos, e o AmpSim não tem relação com esses fabricantes.

---

## Sumário

1. [Instalação (passo a passo)](#instalação-passo-a-passo)
2. [Primeiro uso: escolhendo a placa de som](#primeiro-uso-escolhendo-a-placa-de-som)
3. [Guitarra e Baixo](#guitarra-e-baixo)
4. [Vocal](#vocal), [Plugins VST3 (botão FX)](#plugins-vst3-botão-fx) e [Aba Palco](#aba-palco)
5. [Pad/Piano](#padpiano)
6. [Ao vivo: setlist, metrônomo e saúde do áudio](#ao-vivo-setlist-metrônomo-e-saúde-do-áudio)
7. [Tela remota no celular ou tablet (Webserver)](#tela-remota-no-celular-ou-tablet-webserver)
8. [Compartilhar cenas e presets (menu Arquivo)](#compartilhar-cenas-e-presets-menu-arquivo)
9. [Mapeando o seu controlador MIDI](#mapeando-o-seu-controlador-midi)
10. [Latência: dicas para tocar sem atraso](#latência-dicas-para-tocar-sem-atraso)
11. [Problemas comuns](#problemas-comuns)
12. [Para quem quer mexer no código](#para-quem-quer-mexer-no-código)
13. [Licenças, créditos e marcas](#licenças-créditos-e-marcas)

---

## Instalação (passo a passo)

**Você precisa de:** Windows 10 ou 11 (64 bits), ~700 MB livres (mais os pianos que escolher) e
internet na instalação.

### Jeito fácil: o instalador (recomendado)

1. Baixe o instalador mais novo: **[AmpSim-Setup.exe](https://github.com/MarcelinoJunior/ampsim/releases/latest/download/AmpSim-Setup.exe)**
   (versões anteriores ficam em **https://github.com/MarcelinoJunior/ampsim/releases**).
2. Dê duplo-clique. O Windows pode mostrar “O Windows protegeu o computador” (o instalador não tem
   certificado pago): clique em **Mais informações → Executar assim mesmo**.
3. Escolha o que quer junto:

   | Opção | O que é |
   |---|---|
   | Pianos gravados | Piano de Armário (44 MB) e Piano de Cauda YDP (52 MB) já vêm marcados; o Salamander (296 MB, o melhor) é opcional. Todos podem ser baixados depois na tela **Timbres adicionais** |
   | FlexASIO / ASIO4ALL | Drivers ASIO gratuitos, baixados dos sites oficiais. Só para quem não tem driver ASIO da própria placa (Focusrite, Behringer, Yamaha…) |

4. No fim ele prepara o áudio (cerca de 1 minuto, só na instalação) e abre o AmpSim.

Não precisa de Python nem de permissão de administrador: tudo fica em
`%LOCALAPPDATA%\Programs\AmpSim` e sai pelo **Adicionar ou remover programas** do Windows.

### Pelo código (para quem quer mexer no projeto)

1. Baixe o projeto em **https://github.com/MarcelinoJunior/ampsim** (botão verde *Code →
   Download ZIP*) e extraia numa pasta de **caminho curto**, por exemplo `C:\AmpSim`. Quem usa
   git pode fazer `git clone https://github.com/MarcelinoJunior/ampsim.git C:\AmpSim`.
2. Dê **duplo-clique em `instalar.bat`**. Ele faz tudo sozinho:

   | Passo | O que acontece |
   |---|---|
   | 1 | Instala o **Python 3.13** pelo `winget` (se você ainda não tiver Python 3.11+) |
   | 2 | Cria o ambiente `.venv` e instala as bibliotecas do `requirements.txt` |
   | 3 | Baixa os timbres e motores gratuitos (~33 MB): FluidSynth, banco GeneralUser GS e capturas NAM, da cópia mantida no GitHub do AmpSim |
   | 4 | Pergunta se quer instalar um **driver ASIO gratuito**: ASIO4ALL ou FlexASIO (pelo `winget`) |
   | 5 | Prepara o DSP (≈30 s, só na primeira vez) e cria o atalho **AmpSim** na Área de Trabalho |

3. Abra pelo atalho **AmpSim** (ou `run.bat`).

> O Python e os drivers vêm das **fontes oficiais** (winget). Os timbres e motores vêm de uma
> **cópia mantida no próprio GitHub do AmpSim**, no release
> [extras-1](https://github.com/MarcelinoJunior/ampsim/releases/tag/extras-1), conferida por
> SHA-256. Assim, se algum projeto mudar o lugar dos arquivos, a instalação continua
> funcionando. Se essa cópia falhar, o instalador busca em cada fonte oficial. Os arquivos ficam
> fora do código para as atualizações continuarem leves.

<details>
<summary>Instalação manual (sem o instalador)</summary>

```bat
winget install -e --id Python.Python.3.13
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python tools\baixar_extras.py
winget install -e --id MichaelTippach.ASIO4ALL
.venv\Scripts\python -m ampsim
```
</details>

### Atualizações

O AmpSim se atualiza sozinho. Ao abrir, ele confere o GitHub em segundo plano; se houver versão
nova, baixa e instala sem parar o som. Depois aparece o botão **Reiniciar para atualizar** na
barra de cima. A sessão é salva e o programa abre de novo já na versão nova.

- **Instalado pelo instalador:** baixa o instalador da versão nova (conferido por SHA-256); o
  **Reiniciar para atualizar** roda o instalador em silêncio, que atualiza e abre o AmpSim de novo.

- **Baixado em ZIP:** os arquivos do programa são trocados. A pasta `.venv` (bibliotecas) e a
  `third_party` (timbres) ficam como estão.
- **Instalado com git clone:** usa `git pull` só para avançar (fast-forward). Uma cópia com
  mudanças suas não é tocada.
- **Bibliotecas:** se a versão nova pedir bibliotecas novas, elas são instaladas no `.venv`.

Para desligar, ou para verificar na hora, use **Configurações → Atualizações**.

## Primeiro uso: escolhendo a placa de som

1. Clique na placa/latência no topo (ou menu **Áudio → Placa de som e driver…**).
2. **API de áudio**: use **ASIO** (menor atraso). Sem ASIO, use **Windows WASAPI** com
   "modo exclusivo", ou **WDM-KS**.
3. Escolha a **Entrada** (onde a guitarra/baixo está plugada) e a **Saída** (fone/caixa).
4. **Canal da guitarra / do baixo**: em placas com uma entrada só, use *Entrada 1* nos dois e
   deixe ativa só a trilha que estiver usando.
5. **Buffer**: comece com **128**. Se ouvir estalos, suba para 256; se quiser menos atraso,
   tente 64.
6. Clique em **Aplicar e iniciar**.

Com **ASIO4ALL**, abra **Painel do driver ASIO…** e, na chave inglesa, ligue a entrada e a
saída da sua placa (e desligue as outras). Se a saída aparecer como "Not Connected", nada sai
no fone — é só ligá-la no painel.

**Som saindo pelo próprio teclado** (saída P10 / fones de um M-VAVE SMK-25, Yamaha PSR-E473 ou
Roland VR-730 ligado pelo USB). Há dois caminhos:

- **Configurações → "Usar a saída do teclado (P10 / fones)…"**: procura esses modelos entre as
  saídas de áudio do Windows. Dá preferência ao que estiver escolhido em "Na tela".
- **Conectar com o AmpSim aberto**: se o Windows reconhecer o aparelho como placa de som, o
  AmpSim pergunta se o som deve sair por ele e abre a configuração já com a saída escolhida. É
  só conferir e clicar em **Aplicar e iniciar**. Se nenhum teclado MIDI estiver escolhido, o novo
  já fica ativo.

Se o aparelho não aparecer em Configurações do Windows → Som → Saída, ele só manda MIDI, e o som
continua saindo pela placa do computador. Alguns fabricantes oferecem driver de áudio USB
próprio para o modelo.

## A tela

Todas as abas seguem o mesmo desenho:

| Onde | O que tem |
|---|---|
| **Menus (canto de cima, à esquerda)** | **Arquivo** (abrir, salvar e compartilhar cenas e presets; Sair) · **Exibir** (cada subjanela, a barra de baixo, **Travar subjanelas** e **Restaurar layout padrão**) · **Áudio** (placa de som, ligar/desligar, teclado MIDI, plugins no Master, pânico) · **Ferramentas** (Downloads: timbres e plugins, tela remota) · **Ajuda** (teclas de atalho, atualização, Sobre). Cada subjanela pode ser arrastada, redimensionada pelos divisores ou solta como janela própria (até em outro monitor); o AmpSim lembra o seu layout |
| **Barra de cima** | abas **Guitarra · Baixo · Pad/Piano · Vocal · Palco**; o estado do áudio (clique para ligar/desligar); a placa e a latência (clique para configurar); o **Preset** da aba com **‹ ›** e o botão de salvar; **Webserver** (tela remota) |
| **Banco de Presets** (esquerda) | busca e lista de tudo: timbres do Pad/Piano (prontos e os seus), presets de Guitarra e Baixo, amp/efeitos das teclas e os arquivos `.ampsim` de Documentos\AmpSim. Botão direito num item: exportar, copiar código, excluir |
| **Centro** | a aba aberta |
| **Painel da direita** | **Instrumento / Layer** no Pad/Piano; trilha e gabinete na Guitarra/Baixo |
| **Barra de baixo** | **Pads** (pads contínuos e de bateria), **Faders / Pads** (volume das camadas L1–L4, pad contínuo e pads com mute de emergência; rotação, velocidade da rotação, reverb, drive, delay, vocal, master e Comp.; botão **FX** embaixo dos faders: **L1–L4** (Rotação, Drive, Delay e plugins da camada), **Reverb/Drive/Delay** (tamanho, brilho, tom, repetições…), **Vocal** (os pedais e plugins da voz) e **Comp.** (janela *Compressor da saída*: limiar, razão, ataque, release, joelho, compensação e presets *Suave / Segurar o pedal / Forte*; o fader é quanto comprimir e age antes do Master); os 8 pads e o gravador: REC/STOP grava o som do AmpSim ou uma entrada, e a gravação vai para um pad), **MIDI / Controlador**, **Configurações** e **Equalizador** (curva + RTA da pista escolhida em cima: Guitarra, Baixo, Vocal, Layers, Pad contínuo ou Master). Arraste o divisor de cima para aumentar a barra. A seta à direita recolhe a barra; cada aba lembra se ela fica aberta ou fechada |
| **Teclas de atalho** | Alt+Espaço: mute geral (faixa vermelha “SEM SOM”) · Alt+1 a Alt+4: mute das camadas · Alt+P / Alt+B: mute do pad contínuo / dos pads · Ctrl+→ / Ctrl+←: próximo / anterior preset · F1 a F5: abas · Alt+V: mudo da voz · Esc: pânico · Ctrl+R: gravar · Ctrl+T: tap tempo · Ctrl+Espaço: parar o pad. Troque em Configurações → Teclas de atalho |

![Faders / Pads na barra de baixo](docs/img/mixer.png)

## Guitarra e Baixo

![Aba Guitarra](docs/img/guitarra.png)

- **Amplificador** (seletor único no topo): 7 modelos inspirados em clássicos (Blackface Twin,
  Brit Plexi, Brit 800, AC Top Boost, Recto Modern, SVT Classic, Bass Drive), **capturas NAM**
  de amplificadores reais, **plugins VST3** ou "sem amplificador".
- **Gabinete**: 6 modelos ou um **IR em .wav**.
- **Antes do amp**: Redutor de Ruído (anti-hum 60 Hz, anti-chiado), Noise Gate, Compressor,
  Overdrive. **Depois do amp**: EQ, Chorus, Delay, Reverb.
- **Calibrar ruído**: abafe as cordas e clique — o app mede o chiado da sua entrada e ajusta
  o gate sozinho (essencial em entradas de microfone USB simples).
- **Trilha** (à direita, igual em Guitarra, Baixo e Vocal), na ordem do som:
  - **Entrada**: ganho, medidor com **CLIP**, **Afinador** e **Calibrar ruído** (na Vocal, **Ø Fase**);
  - **Processamento**: plugins (**FX**), canal **Gate / Ganho / Compressor** e o **Gabinete** (na Vocal, **Gate / De-ess /
    Compressor**, a posição dos plugins e o **Modo fala**);
  - **Saída**: **Volume**, **Pan**, medidor e **Mudo**.
- **Equalizador e RTA** embaixo dos pedais (some enquanto a barra de baixo está aberta; feche-a
  ou use **⇱ Abrir em janela**):
  - arraste os pontos para mexer no Equalizador; duplo-clique zera a banda;
  - veja o espectro da **saída** (só desta trilha) e, se quiser, o da **entrada** seca, para
    comparar;
  - **⇱ Abrir em janela** leva o analisador para uma janela própria; **⇲ Fixar embaixo**, ou fechar a janela, traz de
    volta. O mesmo botão está no **Equalizador** da barra de baixo, que também abre em **Exibir → Equalizador em janela
    separada**. Quem está em janela continua funcionando em qualquer aba.
- **Presets** de fábrica (★) e os seus: **‹ ›** na barra de cima para trocar e o disquete para
  salvar.
- **FX**: na linha do título **Processamento**, para pôr até 4 plugins VST3 no fim da cadeia da trilha.

### Afinador

Clique em **Afinador** na trilha (também em **Ferramentas → Afinador…**, num pedal MIDI ou no celular), escolha o
**Instrumento** e toque uma corda de cada vez.

| Ajuste | O que faz |
|---|---|
| **Entrada** | qual canal da placa o afinador ouve; começa na trilha do botão, e funciona com ela desligada |
| **Instrumento** | Guitarra, Violão, Baixo 4 cordas, Baixo 5 cordas, Ukulele ou Cromático; cada entrada lembra o seu |
| **Afinação** | Padrão, ½ tom abaixo, 1 tom abaixo ou Drop (a corda mais grave 1 tom abaixo) |
| **Referência** | a nota Lá, de 430 a 450 Hz (440 é o padrão; útil para acompanhar um piano acústico ou uma gravação) |
| **Sem som enquanto afina** | deixa só esta trilha muda com a janela aberta; ao fechar, o som volta e nada muda nos ajustes |

- A corda que está soando acende (verde: afinada, até 3 cents). O texto diz **Apertar** ou **Afrouxar**.
- **Corda muito frouxa?** Clique nela para travar: o afinador para de procurar a corda mais perto e mostra o quanto falta
  para essa. Clique de novo para voltar ao automático.
- Toque uma corda por vez. Zumbido forte da rede (cabo ruim, captador perto de transformador) atrapalha nas cordas graves
  do baixo: se o ponteiro não parar, resolva o zumbido primeiro.

## Vocal

![Aba Vocal](docs/img/vocal.png)

1. Em **⚙ Áudio**, escolha o **Canal do vocal (microfone)** da sua placa.
2. Ligue a **Trilha do Vocal** (à direita) — ela começa sempre desligada.
3. Escolha um preset ★ (comece por **Voz limpa (culto)**) e ajuste a **Entrada** cantando forte,
   até o medidor chegar perto do amarelo sem acender o **CLIP**.

- **Afinação**: **Autotune** e **Harmonia** (veja abaixo).
- **Limpeza**: Filtro de graves, Noise gate (some o chiado entre as frases) e De-esser.
- **Voz**: Compressor vocal (um controle de "Quantidade") e EQ de voz (Graves, Corpo, Presença,
  Brilho), com a curva desenhada embaixo.
- **Ambiente**: Dobra (engrossa a voz), Delay (em ms ou no BPM) e Reverb (sala, hall, placa).
- **FX**: até 4 plugins VST3, antes ou depois da harmonia/dobra/delay/reverb.
- **Afinador** na trilha: para um violão ligado no canal do microfone. A afinação da voz é o pedal **Autotune**.
- **Modo fala**: tira autotune, harmonia, dobra, delay e reverb para falar entre as músicas, sem perder os ajustes. O
  que já estava soando no delay e no reverb termina sozinho, sem corte.
- Na mesa (barra de baixo) há o fader **Vocal** com mudo (**Alt+V**). A saída passa pelo
  compressor/limitador do Master, que protege as caixas. Microfonia: abaixe o Volume ou o
  retorno, não a Entrada.

### Autotune e Harmonia

O LED do pedal liga e desliga a correção. Em **Tom**, escolha:

| Opção | O que faz |
|---|---|
| **Sem tom (qualquer nota)** | afina para a nota mais próxima, seja ela qual for |
| **C, C#, D…** + **Maior/Menor** | afina só para as notas da escala do tom (o mais seguro quando você sabe o tom da música) |
| **Seguir o tom do pad** | usa o tom do Pad contínuo, quando ele está em tom fixo; sem pad tocando ou seguindo acordes, vale qualquer nota |

- **Velocidade**: baixa fica natural e mantém o vibrato; **100%** gruda na nota na hora (o efeito robótico).
- **Quantidade**: quanto do erro é corrigido. **Tolerância**: nota que já está perto da certa não é mexida.
- O **afinador** dentro do pedal mostra a nota cantada, os cents e o atraso, e funciona com o pedal desligado.
- Trocar de preset **não muda o tom**: ele é da música, não do timbre.
- O atraso costuma ficar entre 1 e 6 ms, mais o buffer da placa. Vozes muito graves atrasam um pouco mais.
- A **Harmonia** só canta em notas sustentadas (some no "S" e na respiração) e usa o tom do Autotune, mesmo com o pedal
  dele desligado. Sem tom escolhido, os intervalos são fixos e nem sempre são as notas da música.
- A afinação funciona com **uma voz por vez**: num microfone com duas pessoas ou com muito instrumento vazando, ela pode
  errar a nota.

## Plugins VST3 (botão FX)

Cada camada do teclado (**L1–L4**), a **Guitarra**, o **Baixo**, a **Vocal** e o **Master** têm um
botão **FX** (verde = plugin ligado, vermelho = erro). Ele abre uma janela com até **4 plugins em
série**: escolha o plugin, ligue/desligue, ajuste o **Mix**, mude a ordem (↑ ↓) e abra o painel
do plugin (⚙). O AmpSim procura plugins nas pastas padrão de VST3 do Windows; em **Ferramentas → Downloads:
timbres e plugins** você instala o **Dragonfly Reverb** (gratuito, GPL-3.0) com um clique. Se um
plugin der erro ou ficar pesado demais, só ele é desligado — o som continua. Os plugins das
camadas e das trilhas vão junto nos presets e músicas; quem recebe um preset precisa ter o mesmo
plugin instalado.

## Aba Palco

Para quem toca **guitarra ou baixo** e, com um controlador MIDI, também dispara **pads** e o **pad contínuo**, tudo
saindo pela mesma interface. Abra em **Palco** (ou **F5**) e escolha **Guitarra** ou **Baixo** em cima.

| Parte | O que tem |
|---|---|
| **Instrumento** | liga/desliga, **Afinador**, os pedais (liga/desliga) e os knobs do amp (Gain, Graves, Médios, Agudos) da guitarra ou do baixo; **Aba completa** abre o resto. À direita, o que a trilha está ouvindo e os medidores das **entradas da placa** com **CLIP** |
| **Trilhas** | como no REAPER, de cima para baixo: **uma trilha por entrada da interface** (Guitar Link: 1; Q-12: 2) com o instrumento plugado nela (**Guitarra/violão**, **Baixo**, **Vocal** ou nada), **Pad contínuo**, **Pads (bateria)** e **Master**. Cada uma: **M** (mudo), **S** (solo: só as trilhas em solo tocam), **FX** (plugins; no Pad contínuo e nos Pads também o EQ), volume, pan, medidor (barra fina = entrada, grossa = saída, vermelho = CLIP) e a faixa com o som dos últimos segundos. Clique numa trilha: os pedais dela aparecem em cima; duplo-clique: a aba completa |
| **Mesa** | embaixo, uma faixa com **fader vertical** e medidor para **Guitarra**, **Baixo**, **Vocal**, **Pad** e **Pads**, cada uma com **FX**, **M** (mudo) e, nas trilhas, **Ganho** e **Comp** (quanto comprimir; 0 = desligado). O **⚙** de cada trilha escolhe **qual entrada da interface** ela ouve (Entrada 1, 2…, **Entradas 1+2** ou desligada). Depois da linha, uma faixa por **par de saídas da interface** (Saída 1-2, 3-4…): o **⚙** escolhe o que sai ali (**Master** ou só o **click do metrônomo**, para o fone), e na faixa do Master ficam o **Comp** da saída, o caráter (**Suave / Pedal / Forte**, no ⚙) e o **FX** do Master |
| **Pad contínuo** | os 12 tons (o mesmo tom de novo para, com fade), o timbre, os ajustes (EQ e ambiente) e **Teclas do controlador** |
| **Pads** | os 8 pads (botão direito: trocar o som) e o conjunto de sons |
| **RTA** | ao lado das trilhas: o Equalizador e o analisador da pista escolhida (de fábrica, o instrumento) |

O preset da barra de cima (‹ ›) é o do instrumento escolhido. **Teclas do controlador** decide o que as teclas fazem
(em qualquer aba): tocar o piano, escolher o tom do pad contínuo ou nada.

**Picotando ou muitas falhas** (o número em vermelho na barra de cima)? Com **WASAPI** e buffer **128** o computador tem
menos de 3 ms para cada pedaço de som: suba o buffer para **256** em **⚙ Áudio**, ou use **ASIO**.

### Interfaces USB simples (Guitar Link, mesinhas tipo Q-12)

Clique em **Interface USB simples…** na aba Palco:

- **Guitar Link e adaptadores de uma entrada**: Guitarra, Baixo e Vocal ouvem a **Entrada 1** (ligue só a trilha do
  instrumento plugado). Chave **HI/LO**: baixo ativo ou captador forte em **LO**. Sem ASIO próprio: use **ASIO4ALL** (com
  a entrada e a saída do Guitar Link marcadas no painel dele) ou **WASAPI exclusivo**, buffer **256** a **48 kHz** (512
  se picotar). Para tudo (instrumento, pad e pads) sair pelo fone do Guitar Link, escolha-o como saída.
- **Mesinhas tipo Q-12**: pelo USB vai a mistura em estéreo e o **PAN** de cada canal decide o lado. Pan do instrumento
  todo para um lado e **Entrada 1** (esquerda) ou **2** (direita); pan no meio, **Entradas 1+2**. Abaixe o canal na
  mesinha (senão o som seco soma com o do AmpSim) e desligue o **LOOPBACK** se houver.
- O assistente também liga o **Noise Gate** e o **Redutor de Ruído** (essas interfaces chiam).

## Pad/Piano

- **Cabeçalho**: o timbre atual, o BPM e os botões **TAP**, **SUST.** (sustain), **OIT −/+** e
  **PARAR** (solta tudo); embaixo, **Layer 1 / Layer 2** e o modo do teclado.
- **Pad contínuo**: os botões grandes **C D E F G A B** (e os sustenidos) ligam o "tapete" no tom; clicar de
  novo no tom que está tocando para (com fade). O botão de ajustes (símbolo de equalizador), dentro da
  caixa, no vão entre D# e F#, abre o EQ e o ambiente do pad.
- **Knobs grandes**: Volume, Reverb, Chorus, Shimmer, Brilho, Ataque, Release e Master.
- **Teclado** na tela. Em **Na tela** dá para trocar pelo desenho de um controlador (M-VAVE
  SMK-25, Yamaha PSR-E473, Roland VR-730), em homenagem aos originais.
- **Instrumento / Layer** (direita): botões **L1 · L2 · L3 · L4** e **+** para adicionar
  camadas (até 4). Em cada camada você escolhe:
  - timbre, volume e oitava;
  - liga/desliga;
  - zona do teclado: teclado todo, mão esquerda ou mão direita (para as camadas 3 e 4);
  - **efeitos próprios**: Rotação, Drive e Delay. Dá para ter rotação só no órgão e delay só no
    piano, por exemplo.

  **Rotação**: Lenta/Rápida como num Leslie (acelera e freia aos poucos). O slider **Veloc.**
  ajusta a velocidade de cada modo. Com **BPM** marcado, ela acompanha o andamento, em voltas
  por tempo. Os controles MIDI de efeito agem na camada escolhida no painel.
- **Tocar · Synth · Amp e efeitos**: troca entre tocar, o Synth AmpSim (pads e baixo pulsante)
  e o amplificador/efeitos da trilha das teclas.

Qualquer knob ou botão da tela pode ir para um controle do seu teclado: **botão direito →
Mapear controle físico…**.

**Timbres prontos** (Banco de Presets ou **‹ ›** lá em cima), por exemplo:

- *Teclados 61/73 teclas*: Piano de Concerto, Piano + Pad (culto), Pad | Piano, Cordas | Piano,
  Órgão Gospel (rotação), Órgão Rock (drive + rotação rápida), Rhodes com Delay…
- *Espaciais (worship)*: **Pad Quente Contínuo (nas teclas)**, que é o som do pad contínuo
  tocado no teclado, Pad Celestial (Shimmer), Céu Aberto, Coral Etéreo, Piano Ambient…
- *Baixo na mão esquerda*: Baixo | Piano, **Baixo Pulsante | Pad (BPM)**…

**Um timbre, dois juntos ou teclado dividido**: em **Teclado**, escolha *Um timbre*, *Dois
juntos (camadas)* ou *Dividido (esq. | dir.)*. No modo dividido aparecem os campos **Mão
direita** e **Mão esquerda**. O desenho do teclado pinta a zona da mão esquerda e mostra o
timbre de cada lado.

O jeito mais rápido é **clicar com o botão direito numa tecla do desenho**. O menu deixa:
- trocar o timbre daquela zona;
- dividir o teclado naquela nota;
- voltar para um timbre só.

**Efeitos das teclas**: Reverb, Chorus, **Shimmer**, **Rotação** (Leslie lenta/rápida),
**Drive**, **Delay** (tempo livre ou no BPM: 1/4, 1/8, 1/8 pontuada…), Ataque, Release, Brilho
e **Sensibilidade ao toque**.

**BPM da música + Tap**: o Baixo Pulsante e o delay no tempo seguem o andamento — digite ou
clique *Tap* no ritmo.

**Pads de bateria (banco A)**: botão direito num pad para escolher entre ~100 sons (com busca
e prévia). Presets: Worship Moderno, Worship Sala Grande, Acústico, Cinemático, Balada Pop…

**Pad contínuo (banco B)**: cada pad liga o "tapete" no tom (C, D, E…); trocar de tom faz
transição suave; tocar de novo o mesmo tom encerra com fade. Para abrir o **EQ do pad contínuo**, clique
com o botão direito num pad B (ou no botão de ajustes dentro da caixa do pad contínuo). Dá para:
- cortar graves e agudos (24 dB/oitava), para tirar os harmônicos que embolam com o baixo ou
  brigam com a voz;
- ajustar graves, médios e agudos;
- mudar a largura estéreo;
- escolher quais notas o pad toca (com ou sem a oitava grave);
- ajustar reverb, chorus, shimmer e os tempos de entrada e saída.

Há atalhos prontos como *Sem embolar* e *Atrás da banda*.

**Teclado do PC** também toca: `A W S E D F T G Y H U J K O L P Ç` (Z/X oitava, C/V força).

## Ao vivo: setlist, metrônomo e saúde do áudio

- **Setlist** (topo da lateral esquerda): monte a ordem do culto. **+ Música** guarda o som de
  agora (timbres, camadas, efeitos, BPM, pad contínuo e pads) com o nome da música; clicar na
  música carrega tudo de uma vez. Se o pad contínuo estiver tocando, ele vai para o tom da música.
  Arraste para mudar a ordem; **◀ ▶**, **Ctrl+PgUp / Ctrl+PgDn** ou um botão/pedal do
  controlador ("Próxima música") trocam de música. Dá para ter vários setlists.
- **Metrônomo:** botão **CLICK** ao lado do TAP: ▶ toca, ■ para (Ctrl+M). Botão direito no CLICK:
  mapear num botão do controlador, volume e compasso; botão direito no **BPM**: mapear num knob
  (60 a 180 BPM). Em
  **Placa de som e driver → Saída do metrônomo**, mande o click para um par de saídas livre da
  placa (ex.: 3-4 nos fones da banda): ele não vaza para o PA.
- **Saúde do áudio:** ao lado da placa, na barra de cima, **● sem falhas** (verde) ou **● N falhas**
  (amarelo/vermelho) no último minuto; clique para ver o histórico e dicas. Se o cabo USB soltar,
  o AmpSim avisa "Áudio caiu" e religa sozinho quando a placa voltar.
- **Pad que segue o acorde** (aba Pads): o tom do pad contínuo acompanha o acorde da mão esquerda
  (abaixo do ponto de divisão), na hora ou na próxima batida do BPM.
- **Pianos gravados** (menu Ferramentas → Downloads: timbres e plugins): Piano de Armário, Piano de Cauda YDP e
  Salamander (Yamaha C5), baixados quando você quiser.

## Tela remota no celular ou tablet (Webserver)

Use um celular, tablet ou outro computador **na mesma rede Wi-Fi** como segunda tela do AmpSim,
direto no navegador (sem instalar nada no aparelho):

1. Clique em **Webserver** na barra de cima e marque **Ligar a tela remota**.
2. Aponte a câmera do celular para o **QR code** (ou digite o link que aparece, ex.
   `http://192.168.0.10:8080`). Na primeira vez o Windows pode perguntar sobre o Firewall:
   permita em **Redes privadas**.
3. Pronto: no topo da página escolha a sessão: **Pad/Piano** (abas embaixo: **Pads, Faders, Setlist,
   Timbre**), **Guitarra**, **Baixo** ou **Vocal**. Com o celular deitado as abas ficam numa coluna à esquerda e
   cada tela em duas colunas; no tablet deitado e no PC, as telas da sessão ficam lado a lado.

O que dá para fazer pelo aparelho: pad contínuo (tom, timbre, parar) e pads de bateria, cada um com
o seu fader de volume em pé e **M**; gravador com **PLAY** (um toque toca uma vez; dois toques seguidos
repetem em loop até o **STOP**, que também aparece no gravador do PC); faders com **MUTE** de cada canal, o **Master** e o **Compressor** da
saída (como na barra de baixo do PC, o trilho do Master acende com o nível que sai para as caixas e o do
Compressor com o quanto ele está abaixando os picos; o Compressor é invertido: 0 = desligado com o
cursor na ponta de cima (no celular, à direita), e quanto mais para baixo/esquerda, mais ele segura o
volume que vai somando com muitas notas presas no pedal e suaviza a queda quando o pedal é solto; também
dá para pôr num knob do teclado; como o Master, fica na sessão e trocar de preset não mexe nele); escolher a música da setlist
(◀ ▶); trocar o preset do Pad/Piano e as camadas (desligar a L2, remover a L3/L4), e **💾 Salvar setup** (guarda o timbre atual em
*Meus timbres*); na **Guitarra** e no **Baixo**: preset (◀ ▶ ou a lista), volume e liga/desliga da
trilha, os pedais (toque liga/desliga, segure para ajustar os knobs dele) e **💾 Salvar preset**;
na **Vocal**, o mesmo, com os pedais **Mic** (liga/desliga o microfone), **Fala** (modo fala), Autotune, Harmonia,
Filtro, Gate, Comp, EQ, Anti-S, Dobra, Delay e Reverb, e a nota que está sendo cantada no alto da tela (o fader Vocal só
aparece para quem tem a tela Vocal).
Tudo vale na hora nos dois lados, sem trocar a aba do PC, e vários aparelhos podem ficar conectados
ao mesmo tempo. O número no canto (ex. *4 ms*) é o atraso da rede.

**Quem vê o quê:** sem senha, qualquer aparelho na rede entra e vê as telas marcadas. Com **usuário
e senha**, crie um usuário para cada pessoa (ex.: *baterista* só com Pads, *guitarrista* só com
Guitarra, *mesa* com Faders) ou use **Espelho** para ver tudo. Em rede aberta (de visitantes), prefira com senha.
A página funciona só dentro da sua rede, não fica na internet. A porta (8080) pode ser trocada na
mesma janela se outro programa já usar.

## Compartilhar cenas e presets (menu Arquivo)

No menu **Arquivo** (canto de cima, à esquerda):

| Opção | O que faz |
|---|---|
| **Salvar cena…** (Ctrl+S) | Guarda tudo o que é som num arquivo `.ampsim`: amps, pedais, timbres, pads, EQ do pad e master. Não guarda a sua placa de áudio nem o mapeamento do seu controlador. |
| **Exportar preset** | Só uma parte: Guitarra, Baixo, Pad/Piano (amp e efeitos) ou os timbres do teclado |
| **Abrir cena ou preset…** (Ctrl+O) | Abre um `.ampsim` recebido. Antes de aplicar, mostra o nome e o autor. |
| **Copiar código para compartilhar** | Gera uma linha de texto (`AMPSIM1:…`) para colar no WhatsApp, num grupo, numa legenda ou num comentário |
| **Colar código recebido…** | Aplica um código colado |

Os arquivos ficam em **Documentos\AmpSim**, prontos para anexar.

Tudo o que vem de fora é conferido antes de entrar:
- só valores conhecidos e dentro da faixa;
- nenhum caminho de arquivo de outro computador;
- plugins VST3 só se já estiverem instalados no seu PC;
- capturas NAM procuradas pelo nome nas suas pastas, com aviso se faltar alguma.

## Mapeando o seu controlador MIDI

1. Conecte o teclado pelo **USB** e escolha-o em **MIDI / Controlador** (barra de baixo).
2. **Qualquer teclado**: em qualquer knob ou botão da tela, clique com o **botão direito →
   Mapear controle físico…**. Abre um **medidor ao vivo** que mostra cada knob, fader ou botão
   que você mexe. O último movido fica selecionado: é só confirmar.
3. **Controlador com pads e knobs** (ex.: SMK-25): **Mapear meu controlador (assistente)…** pede
   um controle de cada vez ("toque o PAD 1", "gire o KNOB 1"…). Na mesma aba você escolhe a
   função de cada knob e botão.
4. **Guitarra, Baixo, Vocal e plugins**: o mesmo botão direito funciona em qualquer knob, LED de pedal
   ou chave dessas abas (volume e liga/desliga da trilha, cada efeito e parâmetro do amp) e, na janela
   **FX**, na chave e no Mix de cada plugin. O botão de **parâmetros** (ícone MIDI) de cada plugin lista
   os parâmetros internos dele para mapear (ex.: o "Wet" de um reverb). Botão direito em ◀ ▶ do preset
   mapeia preset anterior/próximo da aba. Os mapeamentos valem em qualquer aba (dá para tocar baixo
   e mexer no reverb da voz pelo controlador), ficam na sessão e no perfil de cada controlador. Se o
   controle já faz outra coisa, o AmpSim pergunta antes de trocar. Em **MIDI / Controlador →
   Mapeamentos** aparecem todos, por aba, com remover. Plugin mapeado que saiu da cadeia: o
   mapeamento fica inativo até ele voltar. O microfone só liga por um toque no controle mapeado,
   nunca sozinho ao abrir sessão ou preset.
5. **Pad contínuo**: botão direito num **tom** (C, C#, D…) ou num **timbre** → **Mapear controle físico…**. O botão toca
   o pad naquele tom, e o mesmo botão de novo para, com fade; apertar outro tom troca sem parar. No mesmo menu dá para
   mapear **um botão só para parar o pad**. Os mapeados aparecem com um ponto verde e em **Mapeamentos**.
6. **Uma tecla faz outra coisa?** (ex.: trocar o timbre em vez de tocar): olhe o **Monitor** da aba: ele diz
   o que aquela nota faz. Para tirar, remova em **Mapeamentos**; para recomeçar do zero, use **Resetar
   mapeamento** (só o controlador atual; as funções escolhidas nas listas continuam).

## Latência: dicas para tocar sem atraso

- Prefira **ASIO**; feche outros programas de áudio (no ASIO só um programa usa a placa).
- Buffer 64–128 a 48 kHz dá ~3–6 ms por trecho. A barra do topo mostra a latência real e a
  carga de CPU. Passe o mouse no estado do áudio para ver as **falhas** (estalos). Se houver
  falhas, aumente o buffer.
- Notebook na tomada e no modo de energia "Melhor desempenho".

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| Não sai som da guitarra | Veja o **Volume** da trilha (se aparecer "mudo", dê duplo-clique no knob) e se o medidor **in** se mexe |
| Zumbido/chiado agudo | **Calibrar ruído**; abaixe o ganho de entrada; ligue o Redutor de Ruído |
| "Dispositivo indisponível" | Feche outros programas de áudio; no ASIO4ALL, ligue a saída da placa no painel |
| Teclado do PC não toca | Em **Configurações**, marque "Teclado do PC toca as notas" e deixe a janela do AmpSim em primeiro plano |
| Estalos | Aumente o buffer; verifique o contador de falhas no topo |
| Uma tecla não toca e faz outra coisa | Ela foi mapeada como botão: veja o **Monitor** em **MIDI / Controlador** e remova em **Mapeamentos** (ou **Resetar mapeamento**) |
| Erro inesperado | Veja `%APPDATA%\AmpSim\error.log` |

## Para quem quer mexer no código


Python 3.11+ com **Numba** (DSP compilado para código nativo), **PySide6** (interface),
**sounddevice/PortAudio** (ASIO/WASAPI/WDM-KS), **FluidSynth** (timbres SoundFont),
**SciPy/BLAS** (capturas NAM) e **pedalboard** (plugins VST3).

```
ampsim/
  audio/      motor de áudio, dispositivos, FluidSynth, VST3
  dsp/        amplificadores, efeitos, NAM, synth, bateria worship, efeitos das teclas
  midi/       entrada MIDI nativa do Windows
  web/        tela remota: servidor da página (websockets) e a página do celular (web/static)
  ui/         interface (barra superior, banco de presets, Pad/Piano, guitarra/baixo, barra inferior)
  instruments.py   timbres, pads, mapeamento do controlador
tools/        baixar_extras.py (timbres gratuitos), make_icon.py
tests/        testes automáticos (DSP, estabilidade, cliques, latência de CPU)
```

Testes (áudio, estalos, compartilhamento e a interface inteira, sem abrir janela):
`.venv\Scripts\pip install pytest` e `.venv\Scripts\python -m pytest`.

Contribuições são bem-vindas — especialmente **novos timbres gratuitos**, presets de louvor
e traduções.

## Licenças, créditos e marcas

**Código do AmpSim:** [GNU GPL-3.0](LICENSE). Você pode usar, estudar, copiar, modificar e
distribuir o AmpSim, inclusive em igrejas, escolas e projetos sociais, desde que versões
modificadas continuem com o código aberto sob a mesma licença. A lista completa de créditos e
licenças de terceiros está em [CREDITS.md](CREDITS.md).

Componentes de terceiros (baixados pelo instalador, fora do repositório):

| Componente | Licença |
|---|---|
| [FluidSynth](https://github.com/FluidSynth/fluidsynth) | LGPL-2.1 (carregado como DLL) |
| [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS) — S. Christian Collins | licença própria, uso livre inclusive comercial |
| [Capturas NAM](https://github.com/pelennor2170/NAM_models) | GPL-3.0 |
| [Neural Amp Modeler](https://github.com/sdatkinson/NeuralAmpModelerPlugin) (plugin, opcional) | MIT |
| [pedalboard](https://github.com/spotify/pedalboard) (Spotify) | GPL-3.0 |
| [sounddevice](https://github.com/spatialaudio/python-sounddevice) / PortAudio | MIT |
| ASIO4ALL / FlexASIO (opcionais) | freeware / MIT |

### Marcas registradas

Fender, Marshall, Mesa/Boogie, Vox, Ampeg, Orange, EVH, Soldano, Tech 21, M-VAVE, Yamaha,
Roland e demais nomes de equipamentos citados são marcas de seus respectivos titulares. O
AmpSim **não é afiliado, patrocinado nem endossado** por nenhum deles. Os nomes servem apenas
para identificar o estilo de timbre ou o equipamento capturado. As fachadas e os instrumentos
desenhados são **homenagens** aos originais, desenhadas do zero no código, sem usar fotos ou
arquivos oficiais. Marcas, logotipos e imagens pertencem aos titulares, e cada tela exibe esse
aviso.

**Os timbres são exemplos e não têm relação com o som dos originais.** Nenhum som do AmpSim foi
gravado ou extraído desses equipamentos. Eles foram criados pelo programa (synth, bateria,
reverbs) ou vêm de bancos gratuitos como o GeneralUser GS.
