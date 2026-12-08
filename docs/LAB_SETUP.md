# Lab setup: real devices (EVE-NG), Batfish and Wireshark

How to run the program on **real Cisco devices** instead of simulated ones, and turn on
**Batfish**. Everything here is optional: without it the program still works with
`simulated` devices, and Batfish simply shows `SKIPPED`.

`git pull` / `update.bat` only brings the **code**. Batfish and EVE-NG are separate programs
that run on your own laptop, so each of us sets them up once, with the steps below.

What you get at the end:

```
Your laptop (Windows)                       VMware
+---------------------------+               +--------------------------------+
| the program (start.bat)   | --- SSH ----> | EVE-NG: R1, R2, SW1, VPC       |
| .env: BATFISH_HOST=...    | --- 9996 ---> | Ubuntu VM: Docker + Batfish    |
+---------------------------+               +--------------------------------+
```

---

## 1. Batfish (simulates the network before a change)

Batfish reads the devices' configs and calculates what a plan would break (routes lost,
traffic cut...) **without touching any device**. Example of what it adds under a plan:

```
Batfish (routing): R1 loses 10.0.10.0/24 (ospf) ... 4 route(s) lost in total
Batfish (reachability): traffic would be cut: 1.1.1.1 -> 10.0.10.0 worked before, now no route
```

### Don't install Docker Desktop on Windows
Docker Desktop turns on Hyper-V, and then VMware can't run EVE-NG properly
("Virtualized Intel VT-x/EPT is not supported"). Run Batfish **inside a Linux VM** instead.

### Steps (about 20 minutes, once)

1. **A Linux VM in VMware**: any Ubuntu (Desktop or Server). In *VM > Settings*:
   - Memory: **6 GB** (6144 MB)
   - Network Adapter: **NAT** (it gives the VM internet; "Bridged" often has none on Wi-Fi)

2. In the VM's Terminal, check the internet:
   ```bash
   ping -c 3 google.com
   ```
   No answer after switching to NAT? Run `sudo nmcli networking off` then `sudo nmcli networking on`.

3. Install Docker:
   ```bash
   sudo apt update
   sudo apt install -y docker.io
   ```

4. Start Batfish (it downloads about 1-2 GB the first time, then starts by itself every time
   the VM starts):
   ```bash
   sudo docker run -d --name batfish --restart unless-stopped -p 9996:9996 batfish/batfish
   sudo docker ps            # a line with batfish/batfish ... Up
   ```

5. The VM's IP (the `inet 192.168.x.x` line under `ens33`):
   ```bash
   ip a
   ```

6. On **Windows**, check the laptop reaches it (`TcpTestSucceeded : True`):
   ```bash
   powershell Test-NetConnection <VM IP> -Port 9996
   ```

7. In your `.env`, then restart `start.bat`:
   ```
   BATFISH_HOST=<VM IP>
   ```

### Good to know
- Batfish analyzes **Cisco IOS** devices only for now, and needs each device's config.
  The program saves a device's config (backup) the first time it **applies** a change to it.
  Until then that device shows `SKIPPED`. Quick fix: apply a harmless change to each device
  once, e.g. `Set the description of interface Loopback0 on R1 to Test`.
- The VM's IP can change after a restart. If Batfish stops working, run `ip a` again and
  update `BATFISH_HOST`.
- The Ubuntu VM must be running while you use the program.

---

## 2. A simple lab in EVE-NG (real Cisco devices)

Smallest lab where every check of the program can be tried. Every device has a cable to the
laptop (EVE's "Management(Cloud0)" network), so the program reaches each one directly,
no routing needed.

```
              Cloud "Laptop" (Management(Cloud0))
              /            |             \
           e0/3          e0/3           e0/3
            R1 --e0/0--e0/0-- R2 --e0/1--e0/1-- SW1 --e0/0-- VPC
```

| Device | Management IP (used by the program) | EVE node |
|---|---|---|
| R1 | 192.168.56.11 | Cisco IOL, **L3** image (router) |
| R2 | 192.168.56.12 | Cisco IOL, **L3** image (router) |
| SW1 | 192.168.56.13 | Cisco IOL, **l2** image (switch) |
| VPC | 10.0.10.10 (not added to the program: it's a PC, not a network device) | Virtual PC (VPCS) |

The management IPs must be in the same network as your laptop's VMware adapter. EVE shows
it at its login screen ("Use http://192.168.56.133/" means `192.168.56.x`). If yours is
different (e.g. `192.168.43.x`), change the three `192.168.56.x` IPs in the configs.

### Steps
1. In EVE: add the nodes above. For the cloud: *Add an object > Network*,
   Type **Management(Cloud0)** (not "bridge"), name `Laptop`.
2. Draw the cables exactly as in the picture (the cloud asks only for the device's port).
3. *Start all nodes*, wait a minute.
4. Open each node and paste its part of [`lab/simple_lab_config.txt`](../lab/simple_lab_config.txt).
   The `no cdp enable` on e0/3 is important: without it, "Find links" would draw false links
   between devices through the cloud.
5. From Windows: `ping 192.168.56.11`, `.12` and `.13` must answer.
6. In the program: *Tools > Start a new topology*, then add R1, R2 and SW1 with their
   management IP, vendor **cisco_ios**, protocol **ssh** (leave username, password and
   interfaces empty). The login comes from `.env`:
   ```
   DEVICE_USERNAME=admin
   DEVICE_PASSWORD=admin
   DRY_RUN=false
   ```
7. *Find links & IPs*: the picture shows R1 - R2 - SW1, and each device's interfaces are
   saved with their masks.
8. First real change: `Create VLAN 20 named Sales on SW1` > Approve. Then on SW1 in EVE:
   `show vlan brief` shows VLAN 20 Sales.

### Good to know
- Don't *Suspend* the EVE VM while you work. After a resume, check `ping 192.168.56.11`
  and, if a change fails with "TCP connection to device failed", try once more.
- Tests that show the checks on real devices: `Shut down interface Ethernet0/3 on R1`
  (management warning, don't approve), `Set the IP of interface Ethernet0/1 on R1 to
  10.1.2.2/24` (IP already used on R2), `Create VLAN 10 named Sales on SW1` (VLAN 10 is
  "Users"), `Change the IP address of interface Ethernet0/3 on R2 to 192.168.56.22/24`
  (approve: the program follows R2 to its new IP).

---

## 3. Wireshark from EVE without the black window

With the *EVE-NG Windows Client Pack* installed, *Capture* on a link opens Wireshark through
a black command window (it carries the traffic from EVE). To hide that window:

1. Run [`lab/hide_wireshark_window.bat`](../lab/hide_wireshark_window.bat) (double-click > Yes).
2. Undo at any time: double-click `C:\Program Files\EVE-NG\win7_64bit_wireshark.reg`.

If Wireshark says **"End of file on pipe magic during open"**, the connection to EVE failed.
Check it by hand (it must print a tcpdump version):
```bash
"C:\Program Files\EVE-NG\plink.exe" -ssh -batch -pw eve root@<EVE IP> "tcpdump --version"
```
Other hide-the-window scripts found online pass the capture address with extra quotes, which
breaks exactly this connection; the script in `lab/` doesn't.
