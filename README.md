# PSXDOOM-RE — Netplay

Fork do [PSXDOOM-RE](https://github.com/Erick194/PSXDOOM-RE) (engenharia reversa completa do Doom de PlayStation, por [GEC] / Erick194) com um **netcode tolerante a latência** para o modo link cable. Com ele, dois PS1 (ou dois emuladores) jogam Deathmatch e Cooperativo **pela internet**, não só pelo cabo.

> As mudanças ficam no branch [`netplay`](https://github.com/play134/PSXDOOM-RE/tree/netplay). O `master` continua igual ao original.

## O que muda

O link cable original é um lockstep puro: a cada frame os dois consoles trocam 8 bytes e esperam a resposta. Qualquer atraso trava o jogo e um byte perdido dá "net error". Esta versão mantém o lockstep determinístico, mas:

- **Input delay automático**: o atraso (2 a 8 frames) é escolhido no handshake a partir do ping medido, escondendo até ~250 ms de RTT.
- **Redundância**: cada pacote repete os inputs ainda não confirmados, então a perda de um pacote é reparada pelo seguinte.
- **Driver SIO1 por IRQ** com buffer de 1 KB, no lugar da leitura bloqueante da `libcomb`.
- **Quadros com CRC** (`A5 5A tipo len payload crc16`), que ressincronizam sozinhos.
- **Épocas** em cada troca de tela (fase → intermission → fase): pacotes atrasados da tela anterior são descartados.
- **Detecção de desync** assíncrona e timeout de 15 s com aviso ao outro console.

## Protocolo

```
frame := A5 5A  type  len  payload[len]  crc16(type,len,payload)   ; CRC-CCITT, init FFFF, big endian

HELLO (1)  nonce:4 ts:2 echo_ts:2 held:1 flags:1 blob:8
START (2)  p1_nonce:4 delay:1
TICS  (3)  session:1 epoch:1 ack:2 first:2 count:1 cs_frame:2 cs:1 cs_valid:1 { buttons:2 vbls:1 } * count
ABORT (4)  session:1 epoch:1
```

* **Handshake**: os dois mandam HELLO a cada 4 vblanks com um nonce aleatório. O menor nonce vira player 0. O eco de timestamp (descontando `held`) mede o RTT. Quando o player 0 sabe que o outro já o ouviu, escolhe `D` e manda START, que repete até ver um TICS do player 1. O `blob` leva tipo de jogo, dificuldade, mapa e configuração de botões, como no original.
* **TICS**: `ack` = quantos frames do peer já recebi, em sequência. O pacote leva os inputs `[ack_do_peer, loc_next)`, no máximo 24. Sai um pacote por frame; durante um stall, reenvia a cada 2 vblanks. Cerca de 20 a 40 bytes por frame, folgado a 38400 baud.
* **Época**: a cada `MiniLoop`, `epoch++` e o frame volta a 0. Os primeiros `D` frames têm input nulo nos dois lados. Ao sair do loop, o console continua alimentando o peer com os inputs da época anterior até ele também mudar de época.
* `session` = XOR dos nonces; descarta pacotes de uma conexão anterior.


| Arquivo | Função |
| --- | --- |
| `PSXDOOM/psxnet.c`, `psxnet.h` | Núcleo do protocolo (C89, independente de plataforma) |
| `PSXDOOM/psxnet_sio.c` | Driver do SIO1 do PS1 (IRQ8), 117600 baud |
| `PSXDOOM/psxmain.c` | `Link_Conection` / `Update_Conection` / `Sync_Data_Transmission` reescritos |
| `PSXDOOM/d_main.c` | Barreira entre telas no `MiniLoop` |
| `PSXDOOM/p_spec.c` | Correção de desync no timer dos botões de parede |
| `PSXDOOM/doomdef.h` | `NET_TOLERANT` (1 = netcode novo, 0 = original) |
| `tools/build_all.ps1` | Compila, gera o CD e recompila se as LBAs mudarem |
| `tools/extract_disc.py` | Extrai os arquivos do seu CD para `PSXDOOM/GAME/CD/` |

## Download

Baixe o patcher em **[Releases](https://github.com/play134/PSXDOOM-RE/releases)** e arraste o `.cue` do seu CD (SLUS-00077) para cima do `PSXDOOM-NET-patcher.exe`. Ele confere o CD, troca o executável pela versão netplay e remonta o CD numa pasta nova, sem alterar o original. O pacote não contém arquivos do jogo.

Para gerar um release: compile com `tools/build_all.ps1`, rode `python release/make_release.py vX.Y`, faça o commit de `release/` e envie a tag `vX.Y`. O GitHub monta o `.exe` e publica.

## Compilar

Você precisa do **seu próprio CD** do PSX Doom (SLUS-00077). Nenhum arquivo do jogo é distribuído aqui.

1. Instale o Psy-Q SDK ([download](http://www.psxdev.net/downloads.html), [guia de instalação](http://www.psxdev.net/help/psyq_install.html)) em `C:\psyq` e copie o conteúdo da pasta `PSYQ` deste repositório para lá.
2. Extraia os arquivos do seu disco (bin/cue):
   ```powershell
   python tools/extract_disc.py "C:\caminho\Doom (USA).cue" PSXDOOM/GAME/CD
   ```
3. Compile e gere a imagem do CD:
   ```powershell
   powershell -ExecutionPolicy Bypass -File tools/build_all.ps1
   ```
   O resultado é `PSXDOOM/GAME/PSXDOOM.cue` / `.bin`. O script repete a compilação se a tabela de LBAs (`PSXCDABS.C/.H`) mudar.

Para voltar ao netcode original, compile com `NET_TOLERANT` igual a `0` em `PSXDOOM/doomdef.h`.

## Jogar

Cada console fala serial com um PC rodando o **netbridge**, que transforma a serial do link cable em UDP/TCP:

```
PS1 A ──serial── netbridge A ══ internet ══ netbridge B ──serial── PS1 B
```

O jeito mais simples é pelo servidor de pareamento: nenhum jogador abre porta, e o servidor junta dois consoles do mesmo jogo automaticamente.

```powershell
pip install pyserial
python netbridge.py --serial COM3 --baud 117647 --server SERVIDOR:51134
```

- **Console real**: adaptador USB-serial de **3,3 V**. PS1 TX→RX, RX→TX, GND.
- **Emulador** ([PCSX-Redux](https://github.com/grumpycoders/pcsx-redux)): ative o SIO1 como servidor TCP em modo Raw e troque `--serial COM3 --baud 117647` por `--tcp-connect 127.0.0.1:PORTA`.
- Ligação direta sem servidor: um lado usa `--peer IP:PORTA`, o outro só `--udp-bind 0.0.0.0:PORTA`.

Depois, nos dois consoles, entre no menu de link normalmente e escolha o modo.

O netbridge e o servidor de pareamento (`matchserver.py`) ficam num repositório próprio; todas as opções estão descritas no [NETCODE.md](NETCODE.md#bridge-serialudp).

## Estado

- Testado no **PCSX-Redux** (duas instâncias via netbridge, com atraso e perda simulados).
- O núcleo do protocolo passou nos testes de PC com até +120 ms ±60 ms, 25% de perda e 10% de duplicação, com os dois lados sempre em sincronia.

## Créditos

- **[GEC] / Erick194**: engenharia reversa completa do PSX Doom ([PSXDOOM-RE](https://github.com/Erick194/PSXDOOM-RE)). Veja também [CONTRIBUTORS.md](CONTRIBUTORS.md).
- **lameguy64**: [mkpsxiso](https://github.com/Lameguy64/mkpsxiso) (a versão incluída foi modificada por Erick194 para gerar `PSXCDABS.C/.H`).
- **play134**: netcode tolerante a latência, netbridge e servidor de pareamento. YouTube: [@play134](https://www.youtube.com/@play134).

Doom é marca da id Software. Este projeto não contém nem distribui arquivos do jogo.
