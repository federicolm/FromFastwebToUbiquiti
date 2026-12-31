<div align="center">

# FromFastwebToUbiquiti

**Il tuo gateway Ubiquiti al posto del router Fastweb, sulla fibra FTTH Open Fiber.**

[![Licenza: GPL 3.0](https://img.shields.io/badge/licenza-GPL_3.0-A42E2B?style=for-the-badge&logoColor=white&logo=gnu)](#licenza)
[![Python 3.9 o successivo](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=for-the-badge&logoColor=white&logo=python)](fromfastwebtoubiquiti.py)
[![Bash per l'installazione](https://img.shields.io/badge/Bash-installazione-3D8B37?style=for-the-badge&logoColor=white&logo=gnubash)](install.sh)
[![Test automatici: esito dell'ultima esecuzione](https://img.shields.io/github/actions/workflow/status/federicolm/FromFastwebToUbiquiti/tests.yml?style=for-the-badge&logoColor=white&logo=githubactions&label=test%20automatici)](https://github.com/federicolm/FromFastwebToUbiquiti/actions/workflows/tests.yml)

![UniFi OS](https://img.shields.io/badge/UniFi_OS-gateway-0559C9?style=flat-square&logoColor=white&logo=ubiquiti)
![Linux: raw socket e BPF](https://img.shields.io/badge/Linux-raw_socket_%2B_BPF-333333?style=flat-square&logoColor=white&logo=linux)
![Debian 11 e 13](https://img.shields.io/badge/Debian-11_%7C_13-A81D33?style=flat-square&logoColor=white&logo=debian)
![systemd](https://img.shields.io/badge/systemd-servizio-30638E?style=flat-square&logoColor=white)
![DHCP: RFC 2131](https://img.shields.io/badge/DHCP-RFC_2131-5B4B8A?style=flat-square&logoColor=white)
![VLAN 802.1Q](https://img.shields.io/badge/VLAN-802.1Q-5B4B8A?style=flat-square&logoColor=white)
![Wireshark per la cattura](https://img.shields.io/badge/Wireshark-cattura-1679A7?style=flat-square&logoColor=white&logo=wireshark)

[Guida rapida](#guida-rapida) · [Se non funziona](#se-non-funziona) · [Configurazione](#file-di-configurazione) · [FAQ](#faq) · [Licenza](#licenza)

</div>

Su alcune linee Fastweb un gateway UniFi non riceve l'indirizzo IP, perché il server DHCP risponde solo a chi si presenta come il router originale. Questo progetto riproduce sul gateway le richieste DHCP di quel router, ottiene l'IPv4 della linea e lo mantiene attivo.

```mermaid
flowchart LR
    subgraph prima ["Prima"]
        direction LR
        A1(["🌐 Fastweb"]) --- B1["ONT"] --- C1["Router Fastweb"] --- D1["Gateway UniFi"] --- E1(["🏠 Rete di casa"])
    end
    subgraph dopo ["Con questo progetto"]
        direction LR
        A2(["🌐 Fastweb"]) --- B2["ONT"] --- D2["Gateway UniFi"] --- E2(["🏠 Rete di casa"])
    end
```

## Cosa fa

- 🌐 **Porta l'IPv4 pubblico sul gateway**, anche statico, senza il router Fastweb in mezzo.
- ⚡ **Rinnova il lease senza fermare Internet**, circa ogni 4 ore.
- 🔄 **Si ripristina da solo** se UniFi ricrea la WAN o se la connessione cade.
- 🧩 **Si adatta alla propria linea**: i valori stanno in `config.ini` e nel codice non c'è nessun dato personale.
- 🔎 **Controlla la configurazione** prima di toccare la rete e indica il campo da correggere.
- 🧹 **Si disinstalla del tutto** con un comando.

## In breve

| Voce | Dettagli |
|---|---|
| 📜 **Licenza** | [GNU GPL 3.0](#licenza): si può usare, modificare e ridistribuire, mantenendo la stessa licenza |
| 💻 **Linguaggi** | Python 3.9 o successivo per il servizio, Bash per installare e disinstallare |
| 🧰 **Tecnologie** | DHCP, raw socket `AF_PACKET` con filtro BPF, VLAN 802.1Q, policy routing con `iproute2`, systemd |
| 📦 **Dipendenze** | nessuna: basta la libreria standard di Python, già presente sul gateway |
| 🧪 **Test automatici** | eseguiti da GitHub a ogni push con Python 3.9, 3.11, 3.13 e 3.15; dettagli in [Test](#test) |
| ✅ **Provato su** | Cloud Gateway Fiber con firmware 6.1 (Debian 13, Python 3.13) |
| 📶 **Linea** | Fastweb FTTH su rete Open Fiber (BS-GPON), ONT esterno, dati su VLAN 835 / CoS 0 |

> ⚠️ **Non tutte le linee Fastweb usano gli stessi parametri:** verificare sempre la propria prima di applicare questa procedura.

## Indice

| Argomento | Sezioni |
|---|---|
| 🚀 **Per iniziare** | [Guida rapida](#guida-rapida) · [Se non funziona](#se-non-funziona) · [Tornare al router Fastweb](#tornare-al-router-fastweb) · [FAQ](#faq) |
| 📡 **Dati del router Fastweb** | [Come ricavare i parametri](#come-ricavare-i-parametri-dal-router-fastweb-originale) · [Cattura con switch](#cattura-dhcp-con-switch-tra-ont-e-router-originale) · [Cattura con tshark](#cattura-da-windowsmobaxterm-con-tshark) · [Esempio di DHCPREQUEST](#esempio-fittizio-di-dhcprequest-del-router-originale) · [Esempio di OFFER e ACK](#esempio-fittizio-di-dhcpofferdhcpack-fastweb) · [Quali dati usare](#quali-dati-mettere-nel-file-di-configurazione) |
| 🔧 **Configurare e installare** | [Struttura del repository](#struttura-del-repository) · [File di configurazione](#file-di-configurazione) · [Installazione](#installazione) · [Disinstallazione](#disinstallazione) · [Diagnostica](#diagnostica) · [Systemd e watchdog](#systemd-e-watchdog) |
| 🔬 **Come funziona** | [Perché esiste](#perché-esiste-questo-progetto) · [Fastweb usa DHCP standard](#punto-importante-fastweb-usa-dhcp-standard) · [Architettura](#architettura) · [DHCP Options](#le-dhcp-options-osservate) · [Differenze Ubiquiti/Fastweb](#differenze-osservate-tra-ubiquiti-e-router-fastweb) · [Limiti di udhcpc](#perché-busybox-udhcpc-non-è-bastato) · [Client custom](#come-funziona-il-client-custom) · [Rinnovo del lease](#come-viene-rinnovato-il-lease) · [Routing e PBR](#routing-e-pbr-su-ubiquiti) · [Dopo un Apply](#cosa-succede-dopo-applyprovision-dalla-gui-unifi) · [IPv6 / 6RD](#ipv6--6rd---dhcp-option-212) |
| 📚 **Il progetto** | [Test](#test) · [Limitazioni](#limitazioni-attuali) · [Roadmap](#roadmap) · [Sicurezza e privacy](#sicurezza-e-privacy) · [Riferimenti](#riferimenti) · [Licenza](#licenza) · [Disclaimer](#disclaimer) · [Origine](#origine-del-progetto) |

---

## Guida rapida

Dal repository scaricato alla connessione funzionante, un passo alla volta. Spiegazioni e dettagli sono nelle sezioni successive.

### Prima di iniziare: forse non serve

Fastweb [ammette l'uso di un router di proprietà](https://www.fastweb.it/adsl-fibra-ottica/dettagli/altri-modem/) e su alcune linee può bastare la configurazione ufficiale. Impostare la WAN del gateway come al punto 2 del passo 1, collegarla all'ONT e attendere qualche minuto: **se il gateway riceve un indirizzo IPv4, questo progetto non è necessario.**

Se invece resta senza indirizzo, servono:

- il router Fastweb originale, ancora funzionante, e l'ONT esterno;
- un gateway UniFi accessibile via SSH;
- un PC con porta Ethernet e [Wireshark](https://www.wireshark.org/), che include `tshark`;
- uno switch Ethernet, anche unmanaged.

### 1. Preparare il gateway, con il router Fastweb ancora in funzione

Dopo lo scambio dei cavi il gateway resta senza Internet finché il servizio non è attivo: conviene preparare tutto prima.

1. Nell'interfaccia UniFi abilitare SSH in **Settings → Control Plane → Console** (il percorso può cambiare con la versione). L'utente è `root`.
2. In **Settings → Internet** aprire la WAN che verrà collegata all'ONT e impostare IPv4 **DHCP** e **VLAN ID 835**. Non creare una rete 835 in **Settings → Networks**: sarebbe una VLAN della LAN. Impostare anche server DNS manuali, per esempio `1.1.1.1` e `8.8.8.8`, perché lo script non passa a UniFi quelli ricevuti da Fastweb.
3. Da GitHub scaricare il progetto con **Code → Download ZIP**, estrarlo sul PC e copiare nel gateway la cartella che contiene `install.sh`:

   ```bash
   scp -r FromFastwebToUbiquiti-main root@<IP_GATEWAY>:/root/
   ```

   Se compare `subsystem request failed`, usare `scp -O -r` al posto di `scp -r`.
4. Collegarsi con `ssh root@<IP_GATEWAY>` e leggere i nomi usati dal proprio gateway:

   ```bash
   ip -br link | grep '\.835@'
   grep -h '\.835' /etc/iproute2/rt_tables.d/*.conf
   ```

   Esempio di risposta:

   ```text
   eth4.835@eth4    UP    ...
   201 201.eth4.835
   ```

   Qui `wan_interface` è `eth4.835`, `parent_interface` è `eth4` e `routing_table` è `201`. Se il primo comando non stampa nulla, la VLAN 835 non è impostata sulla WAN: tornare al punto 2.

### 2. Catturare il DHCP del router Fastweb

1. Collegare allo switch l'ONT, la porta WAN del router Fastweb e il PC, come nello [schema](#cattura-dhcp-con-switch-tra-ont-e-router-originale).
2. Nelle proprietà della scheda Ethernet del PC togliere la spunta a **Protocollo Internet versione 4** e **versione 6**. Il PC deve solo ascoltare, senza chiedere un indirizzo a Fastweb.
3. Aprire PowerShell e trovare il numero della scheda Ethernet:

   ```powershell
   cd $HOME
   $tshark = "C:\Program Files\Wireshark\tshark.exe"
   & $tshark -D
   ```

4. **Avviare prima la cattura**, qui sulla scheda `10`, e solo dopo spegnere e riaccendere il router Fastweb:

   ```powershell
   & $tshark -i 10 -f "(udp port 67 or udp port 68) or (vlan and (udp port 67 or udp port 68))" -w fastweb-dhcp.pcapng
   ```

5. Quando il router è di nuovo online, fermare la cattura con `Ctrl+C` ed estrarre i valori:

   ```powershell
   & $tshark -r fastweb-dhcp.pcapng -Y "dhcp.type == 1" -T fields -E header=y -E "separator=|" -e eth.src -e dhcp.option.vendor_class_id -e dhcp.option.dhcp_max_message_size -e dhcp.option.request_list_item -e ip.dsfield -e dhcp.flags -e dhcp.option.type -e dhcp.option.requested_ip_address
   ```

   Esempio con valori fittizi:

   ```text
   eth.src|dhcp.option.vendor_class_id|dhcp.option.dhcp_max_message_size|dhcp.option.request_list_item|ip.dsfield|dhcp.flags|dhcp.option.type|dhcp.option.requested_ip_address
   02:11:22:33:44:55|SERCOMM_HW_EXAMPLE_SW_1.2.3/dslforum.org/https|1472|1,2,3,6,28,33,43,120,121,249,212|0xa0|0x0000|53,61,60,57,50,55,0|203.0.113.42
   ```

   Se non compare nessuna riga di valori, ripetere la cattura: la scheda scelta era sbagliata, oppure il router non è stato riavviato mentre la cattura era attiva.
6. Riattivare i due protocolli nella scheda del PC e ricollegare il PC alla rete del gateway.

### 3. Compilare `config.ini`

Sul PC, in PowerShell, nella cartella che contiene `install.sh`:

```powershell
copy config.example.ini config.ini
notepad config.ini
```

| Valore ottenuto | Campo di `config.ini` |
|---|---|
| nomi letti al passo 1 | `parent_interface`, `wan_interface`, `routing_table` |
| `eth.src` | `mac` |
| `dhcp.option.vendor_class_id` | `vendor_class`, senza virgolette |
| `dhcp.option.dhcp_max_message_size` | `max_message_size` |
| `dhcp.option.request_list_item` | `parameter_request_list`, nello stesso ordine |
| `ip.dsfield` | `ip_tos` |
| `dhcp.flags` | `bootp_broadcast_flag`: `false` se `0x0000`, `true` se `0x8000` |
| `dhcp.option.type` | `client_id_mode`: `mac` se l'elenco contiene `61`, altrimenti `none` |
| `dhcp.option.requested_ip_address` | `initial_ip_hint` |

`initial_ip_hint` è facoltativo: sulla linea di prova lo stesso IP statico è stato assegnato anche senza.

Salvare il file e copiarlo nel gateway:

```powershell
scp config.ini root@<IP_GATEWAY>:/root/FromFastwebToUbiquiti-main/
```

Sul gateway non c'è `nano`: per una modifica successiva usare `vi`, oppure correggere il file sul PC e copiarlo di nuovo.

### 4. Installare e controllare

Nel gateway:

```bash
cd /root/FromFastwebToUbiquiti-main
bash install.sh ./config.ini
python3 /data/fromfastwebtoubiquiti/fromfastwebtoubiquiti.py --check-config
```

Deve comparire `Configuration OK`. Se compare `CONFIG ERROR`, il messaggio indica il campo da correggere: modificare `config.ini`, copiarlo di nuovo e ripetere i comandi.

### 5. Scambiare i router e avviare il servizio

1. Spegnere e scollegare il router Fastweb. **I due router non devono mai essere collegati all'ONT nello stesso momento.**
2. Collegare all'ONT la porta WAN del gateway.
3. Avviare il servizio e seguirne il log:

   ```bash
   systemctl enable --now fromfastwebtoubiquiti.service
   journalctl -fu fromfastwebtoubiquiti.service
   ```

La connessione è attiva quando compare `WAN ONLINE`:

```text
DHCPDISCOVER attempt 1 hint=203.0.113.42 xid=0x64909e9a
DHCPOFFER 203.0.113.42 from 192.0.2.1
DHCPACK 203.0.113.42/25 gw 203.0.113.1 lease 28800s T1 14400s T2 14460s
WAN ONLINE: 203.0.113.42/25 -> 203.0.113.1 DNS 192.0.2.53,198.51.100.53
```

È normale che il primo tentativo resti senza risposta e che la connessione arrivi al secondo, dopo circa 5 secondi.

Da questo momento il servizio riparte da solo a ogni avvio del gateway e rinnova il lease circa ogni 4 ore, [senza interrompere il traffico](#come-viene-rinnovato-il-lease).

### Se non funziona

| Cosa si vede | Causa probabile | Cosa fare |
|---|---|---|
| `Waiting for eth4.835 ...` | VLAN 835 non impostata sulla WAN, o nomi sbagliati in `[wan]` | ripetere i punti 2 e 4 del passo 1 |
| `WAN parent interface has no carrier` | cavo o ONT scollegato, o porta sbagliata | controllare il cavo e `parent_interface` |
| `DORA failed: Unable to obtain a DHCP lease` | Fastweb non risponde a questi valori | attendere un paio di minuti: subito dopo un altro scambio Fastweb può ignorare le richieste. Poi confrontare i valori con la cattura, verificare che il router Fastweb sia scollegato e riavviare l'ONT |
| `WAN ONLINE`, ma i siti non si aprono | DNS | impostare server DNS manuali nella WAN |
| `Health-check failed` | `health_target` non risponde al ping | provare `ping -I <IP_WAN> 1.1.1.1` e, se serve, cambiare `health_target` |
| `Renewal not answered` | Fastweb non ha risposto al rinnovo | niente: il lease è ancora valido e lo script riprova da solo |

### Tornare al router Fastweb

```bash
systemctl disable --now fromfastwebtoubiquiti.service
```

Poi scollegare il gateway dall'ONT e ricollegare il router Fastweb. Riavviando il gateway torna anche il MAC originale della sua porta WAN.

---

## Perché esiste questo progetto

Su una linea Fastweb FTTH Open Fiber con ONT esterno, impostare semplicemente:

- VLAN 835;
- DHCP sulla WAN;
- MAC address del router originale;

può non essere sufficiente con alcuni gateway/client DHCP.

Nel caso studiato, il DHCP client standard presente sul Cloud Gateway Fiber inviava correttamente dei `DHCPDISCOVER` su VLAN 835, ma il server Fastweb non rispondeva.

La cattura del traffico del router Fastweb originale ha mostrato che il profilo DHCP differiva in più punti:

- MAC / Client Identifier;
- DHCP Option 60 (Vendor Class Identifier);
- DHCP Option 57 (Maximum DHCP Message Size);
- DHCP Option 55 (Parameter Request List);
- ordine delle opzioni;
- DSCP/TOS dei pacchetti DHCP;
- comportamento del client nelle diverse fasi della state machine DHCP.

Una volta replicato il profilo del router originale, Fastweb ha risposto normalmente con `DHCPOFFER` e `DHCPACK`.

---

## Punto importante: Fastweb usa DHCP standard

È importante evitare una conclusione sbagliata: **Fastweb non usa un protocollo DHCP diverso o proprietario al posto del DHCP standard**.

Le catture hanno mostrato un comportamento pienamente compatibile con la normale state machine DHCP:

```text
DHCPDISCOVER
     ↓
DHCPOFFER
     ↓
DHCPREQUEST
     ↓
DHCPACK
```

In una prima cattura del router originale si vedeva invece direttamente:

```text
DHCPREQUEST
     ↓
DHCPACK
```

Questo non significa che Fastweb salti sempre DISCOVER/OFFER. Il router possedeva già un lease precedente e stava cercando di riutilizzarlo/ripristinarlo. È un comportamento previsto dalla normale state machine DHCP.

La prova definitiva è arrivata generando un `DHCPDISCOVER` custom con il fingerprint corretto: Fastweb ha restituito un `DHCPOFFER`, seguito da un normale `REQUEST → ACK`.

Il punto particolare, almeno sulla linea analizzata, è quindi **la selezione/policy lato DHCP basata sulle caratteristiche del client**, non un protocollo DHCP non standard.

RFC 2131 prevede esplicitamente che un server possa utilizzare Vendor Class e Client Identifier per applicare parametri o policy differenti a client differenti.

---

## Architettura

Topologia finale tipica:

```text
Internet
   |
Fastweb / Open Fiber
   |
ONT esterno
   |
Ethernet
   |
Ubiquiti Gateway
   |
   +-- WAN parent interface
          |
          +-- VLAN 835 / CoS 0
                  |
                  +-- DHCP custom client
```

Sul Cloud Gateway Fiber testato, la WAN fisica era la porta RJ45 10G corrispondente a `eth4`, con subinterfaccia:

```text
eth4.835@eth4
```

**Non dare per scontata questa mappatura su altri modelli o firmware.** Verificarla sempre.

---

## Struttura del repository

La versione pubblicabile separa rigorosamente **codice** e **dati della singola linea**:

```text
FromFastwebToUbiquiti/
├── README.md
├── fromfastwebtoubiquiti.py
├── config.example.ini
├── fromfastwebtoubiquiti.service
├── install.sh
├── uninstall.sh
├── tests/                        # test automatici
├── .github/workflows/tests.yml   # esecuzione dei test su GitHub
├── .gitattributes
├── .gitignore
└── LICENSE

# File solo locale, NON versionati:
# config.ini
# config.personal.ini
```

`fromfastwebtoubiquiti.py` non contiene MAC, IPv4 pubblico, Vendor Class del singolo utente o altri dati specifici della linea. Li legge da un file INI passato con `--config`.

Per un repository pubblico la pratica consigliata è:

```bash
cp config.example.ini config.ini
```

e scrivere i propri valori solo in `config.ini`.

Il `.gitignore` fornito esclude ogni file `.ini` tranne `config.example.ini`, oltre a lease, log e catture di rete. **Non serve svuotare il proprio file privato prima di pubblicare: è più sicuro non versionarlo affatto e pubblicare solo `config.example.ini`.**

---

## File di configurazione

Il progetto usa `configparser` della Python standard library, quindi non richiede moduli Python esterni. Il file di configurazione è diviso in quattro sezioni:

```text
[wan]        parametri Ethernet/VLAN e MAC del CPE originale
[dhcp]       fingerprint DHCP osservato sul router Fastweb
[ubiquiti]   integrazione con routing/PBR e udhcpc di UbiOS
[watchdog]   health-check, retry e tempistiche operative
```

### `config.example.ini`

Il repository deve contenere solo un esempio sanitizzato, per esempio:

```ini
[wan]
parent_interface = eth4
wan_interface = eth4.835
vlan_id = 835
pcp = 0
mac = 02:11:22:33:44:55

[dhcp]
vendor_class = SERCOMM_HW_EXAMPLE_SW_EXAMPLE/dslforum.org/https
max_message_size = 1472
parameter_request_list = 1,2,3,6,28,33,43,120,121,249,212
ip_tos = 0xa0
initial_ip_hint =
client_id_mode = mac
bootp_broadcast_flag = false

[ubiquiti]
routing_table = 201
source_rule_priority = 32502
manage_source_rule = true
freeze_native_udhcpc = true
data_dir = /data/fromfastwebtoubiquiti

[watchdog]
health_target = 1.1.1.1
health_interval_seconds = 20
health_failures_before_redora = 3
renew_before_t1_seconds = 60
interface_poll_seconds = 1
dora_retry_seconds = 5
offer_timeout_seconds = 4
ack_timeout_seconds = 5
```

### Validare il file prima di toccare la rete

Lo script dispone di una modalità che esegue solo parsing e validazione:

```bash
python3 fromfastwebtoubiquiti.py \
  --config ./config.ini \
  --check-config
```

Se il file è valido stampa la configurazione effettiva e termina senza aprire raw socket, modificare interfacce, route o processi DHCP.

### Descrizione completa dei campi e dove ricavarli

| Campo | Significato | Dove trovarlo / come verificarlo | Deve essere catturato? |
|---|---|---|---:|
| `wan.parent_interface` | Interfaccia fisica Ubiquiti collegata all'ONT; è quella usata dal raw socket Ethernet | `ip -d link show`, `ubios-udapi-client get -r /system/configuration`; verificare quale interfaccia è parent della VLAN WAN | No, è locale al gateway |
| `wan.wan_interface` | Subinterfaccia VLAN WAN gestita da UniFi | `ip -d link show`; nell'esempio di laboratorio era della forma `ethX.835@ethX` | No, è locale al gateway |
| `wan.vlan_id` | VLAN ID trasporto dati Fastweb | GUI del router o documentazione Fastweb. In `tshark -V` compare come `802.1Q Virtual LAN ... ID: 835`, ma molte schede Windows rimuovono il tag e allora non si vede | Consigliato |
| `wan.pcp` | 802.1p Priority Code Point/CoS dei frame client | documentazione Fastweb (`0` per i dati). In `tshark -V` compare come `802.1Q Virtual LAN, PRI: 0`, con lo stesso limite delle schede Windows | Consigliato |
| `wan.mac` | MAC WAN del router Fastweb originale | GUI/status router; nella cattura è `eth.src`, il mittente Ethernet delle richieste DHCP | **Sì** |
| `dhcp.vendor_class` | DHCP Option 60 esatta del router originale, senza virgolette | `dhcp.option.vendor_class_id`; in `tshark -V`: `Vendor class identifier` | **Sì** |
| `dhcp.max_message_size` | DHCP Option 57 | `dhcp.option.dhcp_max_message_size`; in `tshark -V`: `Maximum DHCP Message Size` | **Sì** |
| `dhcp.parameter_request_list` | DHCP Option 55, incluso l'ordine | `dhcp.option.request_list_item`; in `tshark -V`: `Parameter Request List` | **Sì** |
| `dhcp.ip_tos` | Byte IPv4 DS/TOS dei pacchetti DHCP del router originale | `ip.dsfield`; in `tshark -V`: `Differentiated Services Field: 0x..` | **Sì** |
| `dhcp.initial_ip_hint` | Ultimo IPv4 noto, inviato come Option 50 nel DISCOVER | GUI/status router o `dhcp.option.requested_ip_address` nella cattura | No, facoltativo |
| `dhcp.client_id_mode` | Come costruire Option 61 | Se `dhcp.option.type` contiene `61` (in `tshark -V`: `Client identifier`), usare `mac`; se Option 61 è assente, usare `none` | Sì |
| `dhcp.bootp_broadcast_flag` | Bit broadcast nel campo BOOTP Flags, non il fatto che l'IP sia 255.255.255.255 | `dhcp.flags`; in `tshark -V`: `Bootp flags: 0x0000 (Unicast)` → `false`; `0x8000 (Broadcast)` → `true` | Sì |
| `ubiquiti.routing_table` | Tabella di routing WAN usata da UbiOS | `ip rule show`, `ip route show table all`, `/etc/iproute2/rt_tables.d/*.conf` | No, dipende da UbiOS |
| `ubiquiti.source_rule_priority` | Priority della rule sorgente creata dal progetto se necessaria | il valore predefinito va bene: le regole di UniFi con la stessa priority non vengono toccate | No |
| `ubiquiti.manage_source_rule` | Se il progetto deve garantire una `ip rule` dalla WAN verso la tabella WAN | Lasciare `true` se senza tale rule il routing sorgente non funziona; `false` se UniFi la gestisce sempre correttamente | No |
| `ubiquiti.freeze_native_udhcpc` | Congela il client DHCP nativo UniFi concorrente con `SIGSTOP` | `ps -ef | grep '[u]dhcpc'`; normalmente `true` nel caso che ha originato il progetto | No |
| `ubiquiti.data_dir` | Directory persistente per `lease.json` | scegliere una directory persistente, tipicamente sotto `/data` | No |
| `watchdog.health_target` | Destinazione usata dal ping di health-check | scegliere un IPv4 stabile e raggiungibile | No |
| `watchdog.health_interval_seconds` | Intervallo tra health-check | scelta operativa | No |
| `watchdog.health_failures_before_redora` | Fallimenti consecutivi prima di rifare DORA | scelta operativa | No |
| `watchdog.renew_before_t1_seconds` | Anticipo rispetto a T1 con cui rinnovare il lease | T1 arriva dal DHCPACK; questo valore è solo il margine | No |
| `watchdog.interface_poll_seconds` | Frequenza del loop che rileva reprovision/interfacce/udhcpc | scelta operativa | No |
| `watchdog.dora_retry_seconds` | Attesa dopo DORA fallito/link senza carrier | scelta operativa | No |
| `watchdog.offer_timeout_seconds` | Timeout attesa DHCPOFFER | scelta operativa | No |
| `watchdog.ack_timeout_seconds` | Timeout attesa DHCPACK, anche nel rinnovo | scelta operativa | No |

### Cosa NON deve essere hard-coded nel config

Lo script apprende dinamicamente da `DHCPOFFER`/`DHCPACK`:

- IPv4 assegnato;
- subnet mask e prefix;
- network;
- default gateway;
- DHCP Server Identifier;
- DNS;
- broadcast address, se presente;
- domain name, se presente;
- lease time;
- T1;
- T2;
- Option 43/120/121/249 in forma raw esadecimale;
- Option 212 / 6RD in forma raw esadecimale.

Il risultato viene scritto in:

```text
<data_dir>/lease.json
```

Questi dati sono stato runtime del lease, non parametri statici dell'abbonamento da copiare nel codice.

---

## Installazione

L'installer è volutamente semplice: **non cerca vecchie proof-of-concept, non modifica altri servizi e non tenta migrazioni**. Copia soltanto i tre componenti runtime del progetto nelle posizioni previste:

```text
/data/fromfastwebtoubiquiti/fromfastwebtoubiquiti.py
/data/fromfastwebtoubiquiti/config.ini
/etc/systemd/system/fromfastwebtoubiquiti.service
```

L'installer esegue inoltre `systemctl daemon-reload`, ma **non abilita e non avvia automaticamente il servizio**. Questo evita che un `config.ini` ancora di esempio possa interferire con la WAN prima che l'utente lo abbia verificato.

### Installazione standard

Dalla directory del repository:

```bash
bash install.sh
```

L'accesso SSH ai gateway UniFi avviene già come `root`, quindi `sudo` non serve.

Senza argomenti `install.sh` applica questa logica:

1. se `/data/fromfastwebtoubiquiti/config.ini` esiste già, lo conserva senza sovrascriverlo;
2. altrimenti, se nella directory del repository esiste `config.ini`, usa quello;
3. altrimenti copia `config.example.ini` come `/data/fromfastwebtoubiquiti/config.ini`.

È anche possibile indicare esplicitamente quale configurazione installare:

```bash
bash install.sh ./config.mia-linea.ini
```

In questo caso il file indicato viene copiato come:

```text
/data/fromfastwebtoubiquiti/config.ini
```

### Validazione prima dell'avvio

Dopo l'installazione verificare sempre il file installato:

```bash
python3 /data/fromfastwebtoubiquiti/fromfastwebtoubiquiti.py \
  --config /data/fromfastwebtoubiquiti/config.ini \
  --check-config
```

`--check-config` valida sintassi e parametri senza aprire raw socket, modificare interfacce, route o processi DHCP.

Quando la configurazione è corretta:

```bash
systemctl enable --now fromfastwebtoubiquiti.service
```

Log live:

```bash
journalctl -fu fromfastwebtoubiquiti.service
```

Stato:

```bash
systemctl is-active fromfastwebtoubiquiti.service
systemctl is-enabled fromfastwebtoubiquiti.service
systemctl --no-pager status fromfastwebtoubiquiti.service
```

### Reinstallazione / aggiornamento

Eseguendo nuovamente:

```bash
bash install.sh
```

lo script Python e la unit systemd vengono aggiornati, mentre un `config.ini` già presente in `/data/fromfastwebtoubiquiti/` viene conservato. Questo permette di aggiornare il codice senza perdere i parametri catturati sulla propria linea.

Se invece si passa esplicitamente un file di configurazione a `install.sh`, quel file sostituisce il `config.ini` installato.

---

## Disinstallazione

`uninstall.sh` rimuove ciò che appartiene all'installazione del progetto. Prima arresta e disabilita il servizio, quindi elimina la unit systemd e la directory runtime del progetto.

```bash
bash uninstall.sh
```

Vengono rimossi:

```text
/etc/systemd/system/fromfastwebtoubiquiti.service
/data/fromfastwebtoubiquiti/
```

Di conseguenza vengono eliminati anche:

```text
/data/fromfastwebtoubiquiti/fromfastwebtoubiquiti.py
/data/fromfastwebtoubiquiti/config.ini
/data/fromfastwebtoubiquiti/lease.json    # se creato durante l'esecuzione
```

> ⚠️ **Attenzione:** la disinstallazione elimina anche il proprio `config.ini`. Se si vogliono conservare i parametri catturati, copiarlo altrove prima di eseguire `uninstall.sh`.

L'uninstaller termina con `systemctl daemon-reload` e pulisce l'eventuale stato `failed` della unit.

---

## Come ricavare i parametri dal router Fastweb originale

Sono utili due fonti:

1. GUI/status del router Fastweb;
2. cattura del traffico DHCP sulla WAN.

Dalla GUI del router originale si possono annotare, a titolo diagnostico:

```text
WAN interface:       ETHERNET_VLAN_835
Type:                DHCP
WAN IPv4:            <CURRENT_PUBLIC_IP>
Netmask:             <CURRENT_NETMASK>
Gateway:             <CURRENT_GATEWAY>
DNS:                 <DNS1>, <DNS2>
WAN MAC:             <ORIGINAL_ROUTER_WAN_MAC>
```

**IP, gateway e DNS non vanno poi copiati come valori permanenti nel progetto:** servono per confrontare ciò che restituisce il DHCP.

Il dato più importante da ottenere fuori dalla GUI è invece il profilo dei pacchetti DHCP.

---

## Cattura DHCP con switch tra ONT e router originale

### Topologia di laboratorio

Durante il reverse engineering è stata usata questa topologia:

```text
                   +----------------+
                   | unmanaged      |
ONT ---------------| switch         |--------------- WAN router Fastweb
                   |                |
                   |                |--------------- PC con Wireshark/tshark
                   +----------------+
```

### Unmanaged vs managed switch

Uno switch unmanaged **non è un TAP e non copia normalmente il traffico unicast su tutte le porte**.

In questo caso è stato sufficiente perché i pacchetti DHCP interessanti erano broadcast e quindi il PC di cattura li vedeva.

Per una cattura completa e ripetibile è preferibile usare:

- switch managed con port mirroring/SPAN;
- Ethernet TAP;
- altra soluzione di mirror del traffico.

Con uno switch unmanaged si può perdere traffico unicast e non bisogna assumere che tutto ciò che passa tra ONT e router sia visibile al PC.

### Attenzione

Il PC usato per sniffare non dovrebbe generare traffico DHCP sulla tratta WAN. L'obiettivo è osservare, non diventare un ulteriore client dell'ONT/access network. In Windows basta togliere la spunta a **Protocollo Internet versione 4** e **versione 6** nelle proprietà della scheda Ethernet: `tshark` continua a catturare.

---

## Cattura da Windows/MobaXterm con tshark

### 1. Elencare le interfacce

Da MobaXterm, richiamando l'eseguibile Windows di Wireshark:

```bash
"/drives/c/Program Files/Wireshark/tshark.exe" -D
```

Esempio:

```text
1. ... (Wi-Fi)
2. ... (Ethernet 2)
10. ... (Ethernet)
...
```

Supponendo che la scheda collegata allo switch sia la `10`:

### 2. Catturare DHCP

Creare prima `C:\Temp` in Windows.

Quando si lancia un eseguibile Windows da MobaXterm, è più affidabile passare a `tshark.exe` un **path Windows**, ad esempio:

```bash
"/drives/c/Program Files/Wireshark/tshark.exe" \
  -i 10 \
  -f "(udp port 67 or udp port 68) or (vlan and (udp port 67 or udp port 68))" \
  -w 'C:\Temp\fastweb-dhcp.pcapng'
```

Nelle prove effettuate, passare `/drives/c/Temp/...` direttamente al programma Windows causava un errore di apertura del file.

Avviare la cattura **prima** di spegnere e riaccendere il router Fastweb, attendere che torni online e poi fermarla con `Ctrl+C`: le richieste DHCP partono soprattutto all'avvio.

La parte `vlan and (...)` del filtro è necessaria perché alcune schede di rete conservano il tag VLAN 835 e altre lo rimuovono. Con il solo `udp port 67 or udp port 68` i pacchetti con il tag non verrebbero catturati.

### 3. Visualizzare solo il DHCP proveniente dal router originale

Sostituire il MAC fittizio con il MAC WAN reale del proprio router:

```bash
"/drives/c/Program Files/Wireshark/tshark.exe" \
  -r 'C:\Temp\fastweb-dhcp.pcapng' \
  -Y "eth.src == 02:11:22:33:44:55 && dhcp" \
  -V
```

### 4. Ottenere un riepilogo compatto

```bash
"/drives/c/Program Files/Wireshark/tshark.exe" \
  -r 'C:\Temp\fastweb-dhcp.pcapng' \
  -Y "dhcp" \
  -T fields \
  -e frame.number \
  -e eth.src \
  -e eth.dst \
  -e dhcp.option.dhcp \
  -e dhcp.option.vendor_class_id \
  -e dhcp.option.requested_ip_address \
  -e ip.src \
  -e ip.dst
```

### 5. Ispezionare un singolo frame

```bash
"/drives/c/Program Files/Wireshark/tshark.exe" \
  -r 'C:\Temp\fastweb-dhcp.pcapng' \
  -Y "frame.number == 4" \
  -V
```

---

## Esempio fittizio di DHCPREQUEST del router originale

I valori seguenti sono intenzionalmente fittizi e usano range riservati alla documentazione.

```text
Ethernet II
  Src: 02:11:22:33:44:55
  Dst: ff:ff:ff:ff:ff:ff

802.1Q
  VLAN: 835
  PCP: 0

IPv4
  Src: 0.0.0.0
  Dst: 255.255.255.255
  TOS: 0xa0 / DSCP CS5

UDP
  68 -> 67

DHCP Request
  Client MAC: 02:11:22:33:44:55

  Option 53: DHCP Message Type = Request
  Option 61: Client Identifier = 01:02:11:22:33:44:55
  Option 60: Vendor Class = "SERCOMM_HW_EXAMPLE_SW_EXAMPLE/dslforum.org/https"
  Option 57: Maximum DHCP Message Size = 1472
  Option 50: Requested IP = 203.0.113.42
  Option 54: Server Identifier = 0.0.0.0
  Option 55: 1,2,3,6,28,33,43,120,121,249,212
```

Il `Server Identifier = 0.0.0.0` qui rappresenta **solo un esempio del pacchetto osservato durante il recupero di un lease già noto**. Non va usato nel normale `DHCPREQUEST` successivo a un `DHCPOFFER`.

Nel normale stato SELECTING il client deve copiare nell'Option 54 il Server Identifier ricevuto nell'OFFER.

---

## Esempio fittizio di DHCPOFFER/DHCPACK Fastweb

```text
DHCP Offer / ACK

Your IP:       203.0.113.42
Server-ID:     192.0.2.1
Subnet Mask:   255.255.255.128
Gateway:       203.0.113.1
DNS:           192.0.2.53, 198.51.100.53
Domain:        fastwebnet.it
Lease Time:    28800
T1:            14400
T2:            14460

Option 43:
  vendor-specific data, ad esempio URL ACS del router ISP

Option 212 / 6RD:
  IPv4MaskLen: 0
  6rdPrefixLen: 32
  6rdPrefix: 2001:db8:100::
  Border Relay: 198.51.100.1
```

**Non copiare IP/gateway/DNS/server-id di un esempio in `config.ini`.** Devono essere appresi dinamicamente.

---

## Quali dati mettere nel file di configurazione

La regola più importante è distinguere **fingerprint del client** da **parametri assegnati dal server**.

Il fingerprint va nel file INI perché deve essere riprodotto prima di ottenere il lease:

```text
MAC WAN
VLAN / PCP
Option 60
Option 57
Option 55 + ordine
Option 61 mode
IPv4 TOS/DSCP
BOOTP flags
```

IP, gateway, DNS, Server-ID, lease, T1/T2 e 6RD invece arrivano **dal server** e non devono essere copiati staticamente nel progetto.

Un esempio fittizio di estrazione:

```text
Ethernet source:       02:11:22:33:44:55
VLAN:                  835
PCP:                   0
IPv4 TOS:              0xa0
DHCP Message:          Request
Client-ID (61):        ether 02:11:22:33:44:55
Vendor-Class (60):     "SERCOMM_HW_EXAMPLE_SW_1.2.3/dslforum.org/https"
MSZ (57):              1472
Requested-IP (50):     203.0.113.42
Server-ID (54):        0.0.0.0
Parameter-Request 55:  1,2,3,6,28,33,43,120,121,249,212
BOOTP flags:            0x0000
```

Diventa:

```ini
[wan]
vlan_id = 835
pcp = 0
mac = 02:11:22:33:44:55

[dhcp]
vendor_class = SERCOMM_HW_EXAMPLE_SW_1.2.3/dslforum.org/https
max_message_size = 1472
parameter_request_list = 1,2,3,6,28,33,43,120,121,249,212
ip_tos = 0xa0
initial_ip_hint = 203.0.113.42
client_id_mode = mac
bootp_broadcast_flag = false
```

`initial_ip_hint` è l'unico indirizzo IPv4 che può comparire nel config e rimane **facoltativo**: serve solo come preferenza/Option 50 iniziale. Lo script accetta comunque l'indirizzo realmente offerto dal server.

---

## Le DHCP Options osservate

### Option 1 - Subnet Mask

Richiesta dal client e restituita dal server.

### Option 2 - Time Offset

Presente nella Parameter Request List del router originale.

### Option 3 - Router / Default Gateway

Restituisce il gateway IPv4 da installare nella routing table WAN.

### Option 6 - DNS Servers

Restituisce uno o più DNS Fastweb.

### Option 15 - Domain Name

Può essere restituita dal server; nelle catture era presente `fastwebnet.it`.

### Option 28 - Broadcast Address

Richiesta dal router originale.

### Option 33 - Static Route

Richiesta dal router originale.

### Option 43 - Vendor-Specific Information

Nel caso studiato conteneva dati di provisioning del router ISP, decodificabili come URL ACS.

Questa informazione è interessante per il reverse engineering del CPE, ma **non è necessaria alla normale connettività IPv4 del gateway sostitutivo**.

### Option 50 - Requested IP Address

Usata come hint/lease precedente.

Nel client custom può essere omessa se non esiste un lease precedente. Il server è libero di offrire un indirizzo diverso.

Nel rinnovo non viene inviata: l'indirizzo in uso è nel campo `ciaddr`.

### Option 51 - IP Address Lease Time

Restituita dal server.

### Option 53 - DHCP Message Type

Valori principali:

```text
1 = DHCPDISCOVER
2 = DHCPOFFER
3 = DHCPREQUEST
5 = DHCPACK
6 = DHCPNAK
```

### Option 54 - Server Identifier

Nel normale DORA:

- arriva nel DHCPOFFER;
- il DHCPREQUEST in stato SELECTING deve indicare il server scelto.

### Option 57 - Maximum DHCP Message Size

Nelle catture del router Fastweb originale era `1472`.

### Option 58 - Renewal Time / T1

Restituita dal server. Indica quando il client dovrebbe entrare in RENEWING.

### Option 59 - Rebinding Time / T2

Restituita dal server. Indica quando il client dovrebbe entrare in REBINDING.

### Option 60 - Vendor Class Identifier

È uno degli elementi più importanti del fingerprint osservato.

RFC 2132 definisce questa option proprio per permettere al client di comunicare il proprio tipo/configurazione al server.

**Ogni utente deve catturare la propria stringa e non assumere che quella di un altro firmware/modello sia sempre valida.**

### Option 61 - Client Identifier

Nel caso studiato era:

```text
01 + WAN MAC
```

dove `01` indica hardware type Ethernet.

### Option 120 - SIP Servers

Richiesta nella PRL del router originale.

### Option 121 - Classless Static Route

Richiesta nella PRL.

### Option 249 - Microsoft Classless Static Route

Richiesta nella PRL.

### Option 212 - 6RD

Usata da Fastweb per fornire i parametri IPv6-over-IPv4 6RD. Vedere la sezione dedicata.

### Parameter Request List completa osservata

```text
1,2,3,6,28,33,43,120,121,249,212
```

L'ordine viene preservato dal client custom.

---

## Differenze osservate tra Ubiquiti e router Fastweb

### DHCPDISCOVER generato dal client Ubiquiti standard

Esempio concettuale:

```text
VLAN 835
PCP 0
TOS 0x00

DHCPDISCOVER
Option 57 = 576
Option 60 = "Ubiquiti UniFi Cloud Gateway Fiber"
Option 61 = MAC client
Option 55 = 1,3,6,12,15,28,42
```

Su questa specifica linea il server non restituiva un OFFER a questo profilo.

### DHCPDISCOVER compatibile con il profilo del router Fastweb

```text
VLAN 835
PCP 0
TOS 0xa0 / DSCP CS5

DHCPDISCOVER
Option 61 = 01 + MAC router originale
Option 60 = Vendor Class catturata dal router originale
Option 57 = 1472
Option 50 = ultimo IP noto, se disponibile
Option 55 = 1,2,3,6,28,33,43,120,121,249,212
```

Con questo profilo è stato ottenuto un normale:

```text
DISCOVER -> OFFER -> REQUEST -> ACK
```

### Nota importante

Da queste prove **non si può concludere che ogni rete Fastweb richieda sempre tutti questi campi**.

Il progetto replica deliberatamente il comportamento del CPE originale per massimizzare la compatibilità e rendere l'approccio adattabile attraverso un file di configurazione.

---

## Perché BusyBox udhcpc non è bastato

Sul gateway testato era disponibile BusyBox `udhcpc` con opzioni utili come:

```text
-r IP
-V VENDOR
-x OPT:VAL
-O OPT
-y PRIORITY
-C
```

Sembrava quindi possibile ricreare il client Fastweb senza scrivere un sender raw.

Tuttavia, sulla versione testata di BusyBox (`1.34.1`) sono emerse differenze pratiche:

1. `udhcpc` inseriva automaticamente `Option 57 = 576`;
2. aggiungendo manualmente `Option 57 = 1472`, il pacchetto conteneva **due Option 57**;
3. il TOS IPv4 restava `0x00` invece di `0xa0`;
4. l'ordine della Parameter Request List non risultava identico;
5. `-r <IP>` aggiungeva l'IP richiesto al DISCOVER, ma non trasformava automaticamente il client in una replica byte-for-byte della state machine osservata.

Per questo il proof-of-concept usa un socket `AF_PACKET` e costruisce direttamente:

- Ethernet;
- 802.1Q;
- IPv4;
- UDP;
- BOOTP/DHCP;
- options.

Il comportamento di `udhcpc` può cambiare tra versioni BusyBox: prima di assumere che sia ancora necessario il client raw, verificare la propria versione.

---

## Come funziona il client custom

La versione pubblicabile è `fromfastwebtoubiquiti.py` e accetta:

```text
--config PATH       file INI da utilizzare
--check-config      valida il file e termina senza modificare la rete
```

Il percorso di default è:

```text
/data/fromfastwebtoubiquiti/config.ini
```

Il client usa esclusivamente la Python standard library e costruisce i frame DHCP tramite `AF_PACKET`, così può controllare esplicitamente VLAN tag, PCP, IPv4 TOS, ordine delle opzioni e fingerprint DHCP.


Flusso logico:

```text
START
  |
  +-- legge config.ini
  |
  +-- aspetta parent_interface e wan_interface
  |
  +-- blocca/congela il DHCP client UniFi concorrente
  |
  +-- imposta il MAC configurato
  |
  +-- invia DHCPDISCOVER custom
  |
  +-- riceve DHCPOFFER
  |
  +-- estrae IP + Server-ID
  |
  +-- invia DHCPREQUEST
  |
  +-- riceve DHCPACK
  |
  +-- estrae:
  |     IP/prefix
  |     gateway
  |     DNS
  |     lease
  |     T1/T2
  |     Option 212
  |
  +-- configura la WAN
  |
  +-- configura la routing table Ubiquiti
  |
  +-- salva il lease
  |
  +-- watchdog
        |
        +-- rileva Apply/Provision
        +-- rileva nuovo udhcpc UniFi
        +-- ripristina IP/route se rimossi
        +-- health-check
        +-- rinnovo prima di T1
```

### Come viene rinnovato il lease

Un minuto prima di T1 (`renew_before_t1_seconds`) lo script chiede di prolungare il lease con un solo `DHCPREQUEST` in broadcast, come nello stato REBINDING di RFC 2131. L'indirizzo in uso è nel campo `ciaddr` e nel mittente IP; le Option 50 e 54 non vengono inviate.

Il motivo è nelle misure fatte sulla linea studiata:

| Richiesta | Risposta | Interruzione del traffico |
|---|---|---|
| DORA completo | ACK dopo circa 5 s, perché il primo DISCOVER resta senza risposta | circa 4,5 s |
| `DHCPREQUEST` di rinnovo in unicast verso il server | nessuna | nessuna |
| `DHCPREQUEST` di rinnovo in broadcast | ACK in 0,1-0,2 s | nessuna |

Il rinnovo avviene mentre il traffico scorre, quindi un filtro nel kernel consegna allo script solo le risposte DHCP. Così è riuscito al primo tentativo anche durante un download a 2,1 Gbit/s.

Il DORA completo resta per l'avvio del servizio, dopo un `Apply` che ricrea il client DHCP di UniFi, quando si perde la connessione e quando il server rifiuta il rinnovo. Se invece il rinnovo non riceve risposta, il lease è ancora valido: lo script riprova a intervalli sempre più brevi e passa al DORA solo a 7/8 della durata del lease.

### Perché il DHCP client UniFi viene congelato

Se il client UniFi standard resta contemporaneamente attivo sulla stessa interfaccia/MAC, può continuare a inviare `DHCPDISCOVER` con un fingerprint differente.

Durante il reverse engineering, il test è diventato affidabile solo isolando il client custom dal client standard.

Il watchdog usa `SIGSTOP` invece di terminare brutalmente il processo, perché il processo padre UbiOS può ricrearlo.

---

## Routing e PBR su Ubiquiti

Nel Cloud Gateway Fiber analizzato, UbiOS aveva associato la WAN `eth4.835` alla routing table:

```text
201 / 201.eth4.835
```

Quando la WAN non aveva ottenuto un lease valido, la tabella poteva risultare vuota o non esistere nel kernel.

Con un lease valido, la struttura attesa è concettualmente:

```text
default via <DHCP_GATEWAY> dev eth4.835
<NETWORK>/<PREFIX> dev eth4.835 src <LEASED_IP>
```

Esempio fittizio:

```text
default via 203.0.113.1 dev eth4.835
203.0.113.0/25 dev eth4.835 scope link src 203.0.113.42
```

### Verifica

```bash
ip route show table 201
ip rule show
ip route get 1.1.1.1 from <LEASED_IP>
```

Non hardcodare `201` senza verificarlo su un modello differente.

### NAT

Sul sistema testato, UniFi aveva già creato una regola `MASQUERADE` sulla WAN `eth4.835`, quindi una volta ripristinati lease e routing la LAN tornava a navigare senza creare NAT custom.

Verifica:

```bash
ubios-udapi-client get -r /system/configuration | jq '."firewall/nat"'
```

---

## Diagnostica

### Stato generale

```bash
echo "===== ADDRESSES ====="
ip -br addr

echo
echo "===== WAN ====="
ip -d link show <WAN_INTERFACE>

echo
echo "===== MAIN ====="
ip route show table main

echo
echo "===== WAN TABLE ====="
ip route show table <ROUTING_TABLE>

echo
echo "===== RULES ====="
ip rule show

echo
echo "===== DHCP CLIENT ====="
ps -ef | grep '[u]dhcpc'
```

### Controllare il MAC effettivo

```bash
cat /sys/class/net/<WAN_INTERFACE>/address
```

### Catturare DHCP sulla parent interface

```bash
tcpdump -eni <PARENT_INTERFACE> -vvv \
  'vlan 835 and udp and (port 67 or port 68)'
```

### Test ARP verso il gateway

Dopo aver ottenuto un lease:

```bash
arping -I <WAN_INTERFACE> -c 3 <DHCP_GATEWAY>
```

Un ARP funzionante dimostra raggiungibilità L2 del gateway, ma **non garantisce da solo che la sessione/IP siano autorizzati per il forwarding Internet**.

### Test routing Internet

```bash
ping -I <LEASED_IP> -c 3 1.1.1.1
```

### Test DNS

```bash
timeout 5 nslookup www.google.it <DHCP_DNS>
```

### Vedere le decisioni di routing

```bash
ip route get 1.1.1.1 from <LEASED_IP>
```

### Diagnostica UbiOS

```bash
ubios-udapi-client get -r /system/configuration > /tmp/ucg-config.json
```

Poi cercare:

```bash
grep -n -E 'eth[0-9]|routingTable|wanFailover|firewall/nat' /tmp/ucg-config.json
```

---

## Cosa succede dopo Apply/Provision dalla GUI UniFi

Un comportamento importante emerso durante i test è che un normale `Apply` dalla GUI può provocare un reprovision della WAN.

Dipende dal firmware e dalla modifica. Con un firmware precedente (Debian 11) era bastato impostare la banda della WAN per azzerarla. Con il firmware 6.1 cambiare la banda non ha toccato client DHCP, indirizzo e rotte, e non si è perso nessun ping.

Effetti osservati:

- rimozione dell'IPv4 applicato runtime;
- svuotamento della routing table WAN;
- terminazione del vecchio `udhcpc`;
- creazione di un nuovo `udhcpc` standard UniFi;
- perdita temporanea della connettività.

Per questo il progetto non può limitarsi a un semplice script “one-shot” eseguito al boot.

Serve un watchdog che controlli continuamente:

```text
wan_interface esiste?
MAC corretto?
udhcpc UniFi concorrente attivo?
lease IPv4 presente?
routing table presente?
source rule presente?
Internet raggiungibile?
```

Quando rileva un reprovision deve poter ripristinare automaticamente lo stato WAN.

---

## Systemd e watchdog

La unit fornita nel repository esegue:

```ini
[Unit]
Description=FromFastwebToUbiquiti DHCP client/watchdog
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /data/fromfastwebtoubiquiti/fromfastwebtoubiquiti.py --config /data/fromfastwebtoubiquiti/config.ini
Restart=always
RestartSec=3
RestartPreventExitStatus=2
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
```

Comandi:

```bash
systemctl daemon-reload
systemctl enable --now fromfastwebtoubiquiti.service
```

Stato:

```bash
systemctl is-active fromfastwebtoubiquiti.service
systemctl is-enabled fromfastwebtoubiquiti.service
systemctl status fromfastwebtoubiquiti.service
```

Log live:

```bash
journalctl -fu fromfastwebtoubiquiti.service
```

### Persistenza

I file runtime vengono installati sotto `/data/fromfastwebtoubiquiti`, mentre la unit viene installata in `/etc/systemd/system/`.

Gli aggiornamenti firmware/provisioning UbiOS possono modificare lo stato runtime e, in alcuni casi, potrebbero richiedere di eseguire nuovamente `install.sh` per riposizionare la unit systemd. L'installer conserva automaticamente un `config.ini` già presente, salvo che venga fornito esplicitamente un nuovo file di configurazione come argomento.

---

## IPv6 / 6RD - DHCP Option 212

Fastweb può restituire `OPTION_6RD` (DHCP Option 212).

RFC 5969 definisce la struttura:

```text
IPv4MaskLen
6rdPrefixLen
6rdPrefix
6rdBRIPv4Address(es)
```

Con un solo Border Relay l'Option 212 è lunga 22 byte.

Esempio fittizio:

```text
IPv4MaskLen:     0
6rdPrefixLen:    32
6rdPrefix:       2001:db8:100::
Border Relay:    198.51.100.1
```

La presenza della Option 212 indica che il CPE può configurare un'interfaccia 6RD.

**Il proof-of-concept attuale richiede e analizza l'Option 212 ma non configura ancora automaticamente il tunnel 6RD.**

---

## Test

### Test automatici

La cartella [tests](tests) contiene i test dello script. GitHub li esegue a ogni push e a ogni pull request con Python 3.9, 3.11, 3.13 e 3.15. Gli esiti sono nella [pagina Actions del repository](https://github.com/federicolm/FromFastwebToUbiquiti/actions/workflows/tests.yml).

| File | Cosa controlla |
|---|---|
| `test_config.py` | lettura di `config.ini`, valori mancanti o sbagliati, messaggi di errore |
| `test_packets.py` | pacchetti inviati a Fastweb, confrontati byte per byte: opzioni e loro ordine, VLAN, TOS, checksum |
| `test_replies.py` | lettura delle risposte del server, anche incomplete o destinate ad altri |
| `test_exchange.py` | richiesta e rinnovo del lease con un server simulato, `Apply` di UniFi, connessione caduta |
| `test_system.py` | regole di routing e filtro BPF |

Per eseguirli sul proprio PC, dalla cartella che contiene `install.sh`:

```bash
python3 -m unittest
```

In Windows il comando è `py -m unittest`, e il test del filtro BPF viene saltato perché richiede Linux. Non servono `root`, una linea Fastweb o altri pacchetti, e la rete del PC non viene toccata.

### Prove su linea reale e simulata

I test automatici non toccano la rete, quindi non provano installazione, comandi `ip` e comportamento di UniFi. Queste parti sono state provate a mano, su due ambienti:

| Ambiente | Cosa è stato provato |
|---|---|
| 🏠 **Linea reale**: Fastweb FTTH con IPv4 statico, Cloud Gateway Fiber, firmware 6.1 (Debian 13, Python 3.13) | installazione e aggiornamento, avvio, navigazione e DNS, rinnovo del lease anche durante un download a 2,1 Gbit/s, `Apply` con cambio della banda |
| 🧪 **Linea simulata**: Debian 11 (Python 3.9), come nei firmware precedenti, e Debian 13 (Python 3.13) | rinnovo accettato, rifiutato o senza risposta, cambio di indirizzo, WAN ricreata da UniFi, cavo scollegato, riavvio, errori di configurazione, installazione e disinstallazione |

Con questa versione, il ripristino dopo una WAN ricreata da UniFi e il riavvio del gateway non sono ancora stati provati sulla linea reale.

---

## Limitazioni attuali

1. **Interruzioni brevi**: l'avvio del servizio, un `Apply` che ricrea la WAN e la perdita della connessione richiedono un DORA completo, che ferma il traffico per circa 5 secondi. Il rinnovo periodico non lo ferma.
2. **IPv6**: Option 212 è ricevuta ma il tunnel 6RD non è ancora configurato.
3. **Ubiquiti internals**: routing table, interface names e comportamento di `ubios-udapi-server` possono cambiare tra modelli/firmware.
4. **Aggiornamenti del firmware**: sul gateway di prova una unit in `/etc/systemd/system` è sopravvissuta al passaggio da Debian 11 a Debian 13. Se dopo un aggiornamento il servizio manca, eseguire di nuovo `install.sh`.
5. **VoIP**: questo progetto è focalizzato sul traffico dati. La fonia Fastweb può richiedere parametri e CoS differenti.
6. **Single test environment**: il fingerprint necessario può cambiare tra modelli Fastweb, firmware e aree di rete.
7. **Policy rule esistenti**: lo script evita di aggiungere una nuova source rule quando ne trova già una equivalente verso la stessa routing table, ma non elimina automaticamente eventuali duplicati creati in passato da altre versioni/script.
8. **Interface discovery**: il mapping `eth4`/`eth4.835` non deve essere assunto universalmente.

---

## Roadmap

- [x] Spostare tutti i parametri utente in `config.ini`.
- [x] Nessun MAC/IP reale nel codice o nel `config.example.ini`.
- [ ] Auto-discovery opzionale della WAN Ubiquiti.
- [x] DORA completo da zero senza dipendenza obbligatoria da un IP precedente.
- [x] Persistenza dell'ultimo lease come semplice hint.
- [x] Rinnovo del lease con un `DHCPREQUEST` broadcast (REBINDING), senza interrompere il traffico.
- [x] Riconoscere DHCPNAK e riprovare il DORA.
- [ ] Configurazione automatica 6RD da Option 212.
- [x] Evitare la creazione di una nuova `ip rule` se ne esiste già una equivalente.
- [ ] Pulizia opzionale di duplicati `ip rule` preesistenti.
- [x] Recovery automatico dopo Apply/Provision.
- [x] Installer e uninstaller idempotenti e non distruttivi verso un `config.ini` esistente durante la reinstallazione.
- [ ] `diagnose.sh` con output sanitizzato.
- [ ] Supporto/test esplicito su altri Ubiquiti Gateway.
- [x] Supporto a fingerprint Fastweb differenti attraverso config.
- [x] Test automatici del parser DHCP/frame builder.

---

## Sicurezza e privacy

Prima di aprire una issue o pubblicare una cattura, rimuovere almeno:

- WAN MAC reale;
- IPv4 pubblico reale;
- i file di cattura `.pcapng` e `lease.json`, che contengono entrambi i dati precedenti;
- serial number del router;
- eventuali credenziali;
- token UniFi;
- secret RADIUS;
- URL/parametri ACS se considerati sensibili;
- informazioni identificative dell'abbonamento.

Usare nei bug report range riservati alla documentazione:

```text
IPv4:
192.0.2.0/24
198.51.100.0/24
203.0.113.0/24

IPv6:
2001:db8::/32

MAC di esempio localmente amministrato:
02:11:22:33:44:55
```

Non pubblicare un dump completo di `ubios-udapi-client get -r /system/configuration` senza averlo prima sanitizzato: può contenere informazioni interne non necessarie al troubleshooting.

---

## FAQ

### Basta impostare VLAN 835 e clonare il MAC?

Non necessariamente. Nel caso analizzato il MAC corretto e la VLAN corretta non erano sufficienti quando il DHCP client continuava a presentarsi con il fingerprint Ubiquiti standard.

### Fastweb usa un DHCP proprietario?

No. È stato verificato un normale DORA DHCP. Il problema era il profilo del client e la policy applicata dal server/access network.

### Devo copiare l'IP pubblico del router originale?

No. Può essere usato temporaneamente come hint, ma il client deve accettare e configurare l'IP realmente offerto dal DHCP server.

### Devo copiare gateway e DNS nel config?

No. Devono essere letti dall'ACK.

### Serve davvero il MAC del router originale?

Tutte le prove riuscite usavano il MAC originale, anche come Client Identifier. Il profilo corretto con un MAC diverso non è stato provato, quindi conviene usare quello originale.

### Posso usare uno switch unmanaged per sniffare?

Solo con cautela. I broadcast DHCP sono spesso visibili, ma non è una vera funzione di port mirroring. Per una cattura completa usare un managed switch con SPAN/mirror o un TAP.

### Perché congelare `udhcpc` invece di ucciderlo?

Perché UbiOS può ricrearlo. `SIGSTOP` permette al processo di restare presente ma impedisce che continui a trasmettere DHCP concorrente.

### Cosa succede quando fermo il servizio custom?

Lo script riattiva con `SIGCONT` i processi `udhcpc` che aveva congelato. L'indirizzo e le rotte già configurati restano attivi finché UniFi non li modifica o il gateway non viene riavviato.

---

## Riferimenti

### Fastweb

- Modem alternativi / parametri tecnici:  
  https://www.fastweb.it/adsl-fibra-ottica/dettagli/altri-modem/
- Compatibilità tecniche del modem di proprietà:  
  https://www.fastweb.it/myfastweb/assistenza/guide/compatibilita-tecniche-del-modem-di-tua-proprieta/

La documentazione Fastweb indica per **Fibra BS-GPON/Open Fiber** una WAN Ethernet verso ONT in modalità tagged con **VLAN ID 835** e **CoS 0 per il traffico dati**.

### DHCP

- RFC 2131 - Dynamic Host Configuration Protocol  
  https://www.rfc-editor.org/rfc/rfc2131.html
- RFC 2132 - DHCP Options and BOOTP Vendor Extensions  
  https://www.rfc-editor.org/rfc/rfc2132.html

### 6RD

- RFC 5969 - IPv6 Rapid Deployment on IPv4 Infrastructures (6rd)  
  https://www.rfc-editor.org/rfc/rfc5969.html

---

## Licenza

Il progetto è distribuito con la [GNU General Public License v3.0](LICENSE). In sintesi:

- ✅ si può usare, studiare, modificare e ridistribuire, anche a scopo commerciale;
- 🔁 chi distribuisce il programma, anche modificato, deve fornirne il codice sorgente con la stessa licenza;
- 🚫 non c'è alcuna garanzia.

Questa sintesi non sostituisce il testo completo della licenza.

---

## Disclaimer

Questo progetto non è affiliato né supportato ufficialmente da Fastweb, Open Fiber o Ubiquiti.

Le procedure descritte modificano il comportamento WAN di un gateway e utilizzano interfacce/servizi interni UbiOS che possono cambiare tra release. Utilizzare esclusivamente su linee e apparati propri, comprendendo i rischi di perdita temporanea della connettività.

Le configurazioni Fastweb possono variare in base a tecnologia, area, profilo commerciale e firmware del CPE. **Catturare e verificare sempre il proprio traffico invece di copiare ciecamente i parametri di un altro utente.**

---

## Origine del progetto

`FromFastwebToUbiquiti` nasce da una sessione di troubleshooting reale in cui sono stati progressivamente verificati:

1. link fisico ONT ↔ gateway;
2. VLAN 835;
3. MAC cloning;
4. ARP verso il gateway Fastweb;
5. routing e policy routing Ubiquiti;
6. cattura del DHCP del router originale;
7. replica del DHCPREQUEST;
8. replica del DHCPDISCOVER;
9. DORA completo custom;
10. routing/NAT LAN → WAN;
11. comportamento UbiOS dopo Apply/Provision;
12. watchdog persistente.

L'obiettivo del repository è trasformare quella procedura manuale in uno strumento **configurabile, ripetibile e soprattutto non legato ai dati di un singolo abbonamento**.
