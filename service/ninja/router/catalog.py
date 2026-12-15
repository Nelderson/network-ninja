"""Known home routers / ISP gateways and how to point their DNS at Network Ninja.

Menu paths drift with firmware updates, so steps are written to be recognisable
rather than pixel-exact. `lan_dns` means the router hands *our* IP to devices via
DHCP (best: per-device visibility). `wan_dns` means the router itself forwards to
us, so every query looks like it came from the router.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Router:
    id: str
    name: str
    keywords: tuple[str, ...]          # matched (lowercase) against title/body/headers/redirects
    admin_hint: str
    support: str                       # lan_dns | wan_dns | app | locked
    steps: tuple[str, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)


LOCKED_WORKAROUNDS = (
    "Option A: put your own router behind the ISP gateway (bridge/passthrough mode) and set DNS there.",
    "Option B: set DNS to {ip} manually on the devices you care about most (phones, PCs, TVs).",
    "Option C (advanced, Linux host): turn off the gateway's DHCP and let AdGuard Home serve DHCP.",
)

ROUTERS: tuple[Router, ...] = (
    Router("xfinity", "Xfinity (Comcast) gateway",
           ("xfinity", "comcast", "xb7", "xb8", "xb6"),
           "http://10.0.0.1 (or the Xfinity app)", "locked",
           ("Xfinity gateways don't allow changing the DNS server they hand out.",),
           LOCKED_WORKAROUNDS),
    Router("cox", "Cox Panoramic Wifi gateway",
           ("cox", "panoramic"),
           "http://192.168.0.1 (or the Cox app)", "locked",
           ("Cox Panoramic gateways don't allow changing the DNS server they hand out.",),
           LOCKED_WORKAROUNDS),
    Router("verizon_fios", "Verizon Fios Router (G3100 / CR1000A / G1100)",
           ("verizon", "fios", "g3100", "cr1000a", "g1100", "mynetworksettings"),
           "http://192.168.1.1 or https://mynetworksettings.com (password on the router label)",
           "lan_dns",
           ("Log in and open Advanced (accept the warning).",
            "Go to Network Settings > IPv4 Address Distribution (DHCP), and edit the LAN connection.",
            "Set the DNS server option to 'Use the following DNS server' and enter {ip}.",
            "Save, then reconnect a device to Wi-Fi to pick up the change."),
           ("Firmware layouts vary; look for DHCP / 'DNS server' under the LAN or Network settings, "
            "not the Broadband/WAN connection.",)),
    Router("att", "AT&T gateway (BGW210 / BGW320 / Pace)",
           ("at&t", "att.com", "bgw210", "bgw320", "uverse", "u-verse"),
           "http://192.168.1.254", "locked",
           ("AT&T gateways don't allow changing the DNS server handed out over DHCP.",),
           LOCKED_WORKAROUNDS),
    Router("spectrum", "Spectrum WiFi router",
           ("spectrum", "charter", "sagemcom", "askey", "sax1v1", "rac2v1"),
           "My Spectrum app", "locked",
           ("Spectrum-managed routers don't expose custom DNS settings.",),
           LOCKED_WORKAROUNDS),
    Router("tmobile", "T-Mobile Home Internet gateway",
           ("t-mobile", "tmobile", "sagemcom fast", "arcadyan", "nokia 5g"),
           "T-Mobile Internet app", "locked",
           ("T-Mobile 5G gateways don't allow custom DNS.",),
           LOCKED_WORKAROUNDS),
    Router("google", "Google Nest Wifi / Google Wifi",
           ("google wifi", "nest wifi", "onhub"),
           "Google Home app", "app",
           ("Open the Google Home app > Wi-Fi > Settings (gear) > Advanced networking > DNS.",
            "Choose Custom and enter {ip} as the primary DNS server. Save."),
           ("Google Wifi may forward DNS itself, in which case all queries appear to come from it.",)),
    Router("eero", "eero",
           ("eero",),
           "eero app", "app",
           ("Open the eero app > Settings > Network settings > DNS.",
            "Choose Custom DNS and enter {ip}. Save; the network restarts briefly."),
           ("eero may forward DNS itself, in which case all queries appear to come from the eero.",)),
    Router("netgear", "NETGEAR (Nighthawk / Orbi)",
           ("netgear", "nighthawk", "orbi", "routerlogin"),
           "http://routerlogin.net", "wan_dns",
           ("Log in and open Internet (Basic) settings.",
            "Under Domain Name Server (DNS) Address, choose 'Use These DNS Servers'.",
            "Enter {ip} as Primary DNS and Apply."),
           ("NETGEAR forwards DNS through the router, so all queries appear to come from it. "
            "Per-device detail needs DNS set on devices, or a router that sets DHCP DNS.",)),
    Router("tplink", "TP-Link (Archer / Deco)",
           ("tp-link", "tplink", "archer", "deco", "tplinkwifi"),
           "http://tplinkwifi.net (Deco: the Deco app)", "lan_dns",
           ("Archer: Advanced > Network > DHCP Server.",
            "Set Primary DNS to {ip} and Save.",
            "Deco: More > Advanced > DHCP Server > DNS Address > Custom > {ip}."),
           ()),
    Router("asus", "ASUS router",
           ("asus", "asuswrt", "rt-ax", "rt-ac", "zenwifi", "router.asus.com"),
           "http://router.asus.com", "lan_dns",
           ("Advanced Settings > LAN > DHCP Server tab.",
            "Set DNS Server 1 to {ip} and clear DNS Server 2. Apply."),
           ("If 'Advertise router's IP in addition to user-specified DNS' is on, turn it off.",)),
    Router("linksys", "Linksys (Smart Wi-Fi / Velop)",
           ("linksys", "velop", "myrouter.local"),
           "http://myrouter.local", "lan_dns",
           ("Connectivity > Local Network > DHCP Server.",
            "Set Static DNS 1 to {ip}. Apply."),
           ()),
    Router("unifi", "Ubiquiti UniFi",
           ("unifi", "ubiquiti", "ubnt"),
           "UniFi Network app/controller", "lan_dns",
           ("Settings > Networks > (your LAN) > DHCP > DHCP Service Management.",
            "Set DNS Server to Manual and enter {ip}. Apply."),
           ()),
    Router("openwrt", "OpenWrt (LuCI)",
           ("openwrt", "luci"),
           "http://192.168.1.1", "lan_dns",
           ("Network > Interfaces > LAN > Edit > DHCP Server > Advanced Settings.",
            "Add DHCP-Option: 6,{ip}. Save & Apply."),
           ()),
    Router("pfsense", "pfSense / OPNsense",
           ("pfsense", "opnsense"),
           "Router web UI", "lan_dns",
           ("Services > DHCP Server (ISC/Kea) > LAN.",
            "Set DNS servers to {ip}. Save."),
           ()),
)

GENERIC = Router(
    "generic", "Unrecognised router", (), "http://{gateway}", "lan_dns",
    ("Open http://{gateway} in a browser and log in (the password is often on a label on the router).",
     "Look for LAN / DHCP Server settings (not Internet/WAN).",
     "Set the primary DNS server to {ip}, remove any secondary DNS, and save.",
     "Reconnect a device to Wi-Fi and run: nslookup example.com (it should answer from {ip})."),
    ("If you can only find DNS under Internet/WAN settings, that still filters, but every query "
     "will look like it came from the router.",
     "If there's no DNS setting at all, your ISP has locked it. "
     "Set DNS to {ip} on individual devices instead."),
)
