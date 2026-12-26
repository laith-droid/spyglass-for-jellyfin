"""The guest guide: what an admin sends to someone they invite, as phone-sized pages.

The text lives here once. The Bridge shows `pages()` as a preview, and `pdf()` draws the same blocks. The
server makes the file because an app on an iPhone's home screen cannot print, and because on a private
network a guest can't open Spyglass until the guide has helped them connect.

In block text, **double asterisks** mark bold. It says "your Jellyfin Admin", never a person's name.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fpdf import FPDF
from pydantic import BaseModel

ASSETS = Path(__file__).resolve().parent / "assets"
WIDTH, HEIGHT = 390, 700  # points; one phone screen
SIDE = 26
INNER = WIDTH - 2 * SIDE

TAILSCALE_IOS = "https://apps.apple.com/app/tailscale/id1470499037"
TAILSCALE_ANDROID = "https://play.google.com/store/apps/details?id=com.tailscale.ipn"
SWIFTFIN = "https://apps.apple.com/app/swiftfin/id1604098728"
JELLYFIN_ANDROID = "https://play.google.com/store/apps/details?id=org.jellyfin.mobile"
JELLYFIN_IOS = "https://apps.apple.com/app/jellyfin-mobile/id1480192618"


class Block(BaseModel):
    kind: Literal[
        "text", "muted", "button", "outline", "steps", "card", "warning", "bubble", "address", "heading"
    ]
    text: str = ""
    title: str = ""
    url: str = ""
    items: list[str] = []


class Page(BaseModel):
    cover: bool = False
    label: str = ""
    title: str
    blocks: list[Block]


@dataclass(frozen=True)
class Details:
    connection: Literal["tailscale", "web"]
    device: str  # the server's name in the Tailscale app; unused for "web"
    spyglass: str
    jellyfin: str


def _text(text: str) -> Block:
    return Block(kind="text", text=text)


def _muted(text: str) -> Block:
    return Block(kind="muted", text=text)


def _steps(*items: str) -> Block:
    return Block(kind="steps", items=list(items))


def _card(title: str, text: str) -> Block:
    return Block(kind="card", title=title, text=text)


def _warning(title: str, text: str) -> Block:
    return Block(kind="warning", title=title, text=text)


def pages(d: Details) -> list[Page]:
    vpn = d.connection == "tailscale"
    numbered: list[Page] = []
    if vpn:
        numbered += [
            Page(
                title="Get Tailscale",
                blocks=[
                    _text("This free app is your private connection to the server."),
                    Block(kind="button", text="Get it for iPhone or iPad", url=TAILSCALE_IOS),
                    Block(kind="outline", text="Get it for Android", url=TAILSCALE_ANDROID),
                    _steps(
                        "Open Tailscale and sign up with Google, Apple or Microsoft.",
                        "When your phone asks to add a VPN, tap **Allow** or **OK**.",
                        "You can skip anything about adding more devices.",
                    ),
                    _warning(
                        "Signing up with Apple?",
                        "Choose **Share My Email**, not Hide My Email, or the invite won't match.",
                    ),
                ],
            ),
            Page(
                title="Send your email to your Jellyfin Admin",
                blocks=[
                    _text("Use the email you just signed up to Tailscale with."),
                    Block(kind="bubble", text="My Tailscale email is yourname@example.com"),
                    _muted("Not sure which one? Open Tailscale and tap your picture or initial at the top."),
                    _card(
                        "Then stop here",
                        "Your Jellyfin Admin will send you:\n• an invite, by email\n• a "
                        "username and password",
                    ),
                    _muted("Once you have both, go on to step 3."),
                ],
            ),
            Page(
                title="Accept the invite",
                blocks=[
                    _steps(
                        "On your phone, open the email from Tailscale. Check your spam "
                        "folder if it isn't there.",
                        "Tap the link in it, and sign in the **same way you signed up**.",
                        "Accept the invite.",
                        "Open the Tailscale app and make sure the switch at the top is **on**.",
                    ),
                    _card("It worked if you see the server", f"In Tailscale it is called **{d.device}**."),
                    _warning(
                        "Leave Tailscale on",
                        "You need it whenever you want to watch. Nothing loads without it.",
                    ),
                ],
            ),
        ]
    phone = [
        _text(f"{'With Tailscale on, tap' if vpn else 'Tap'} this button. On iPhone, open it in **Safari**."),
        Block(kind="button", text="Open Spyglass", url=d.spyglass),
        Block(kind="address", text=d.spyglass, url=d.spyglass),
        _steps(
            "Follow the steps on screen to add Spyglass to your home screen.",
            "Open Spyglass from its new icon.",
            "Sign in with the username and password from your Jellyfin Admin.",
        ),
    ]
    if vpn:
        phone.append(_muted("If it won't load, check that Tailscale is on."))
    numbered += [
        Page(title="Add Spyglass to your phone", blocks=phone),
        Page(
            title="Get the app to watch on",
            blocks=[
                Block(kind="button", text="iPhone or iPad: get Swiftfin", url=SWIFTFIN),
                Block(kind="outline", text="Android: get Jellyfin", url=JELLYFIN_ANDROID),
                _text("When the app asks for a server, enter:"),
                Block(kind="address", text=d.jellyfin, url=d.jellyfin),
                _text("Sign in with the **same username and password** as Spyglass."),
                Block(kind="muted", text="On iPhone, the Jellyfin app works too.", url=JELLYFIN_IOS),
                _card(
                    "You're all set",
                    "Search in Spyglass. If the server has it, press **Play in Jellyfin**. "
                    "If not, request it.",
                ),
            ],
        ),
    ]
    for number, page in enumerate(numbered, 1):
        page.label = f"Step {number} of {len(numbered)}"

    cover = Page(
        cover=True,
        title="Welcome aboard",
        blocks=[
            _text("Watch movies and shows from the server's library, and ask for anything that's missing."),
            _steps(*(p.title for p in numbered)),
        ],
    )
    space = Page(
        label="Good to know",
        title="Your storage space",
        blocks=[
            _text(
                "You get your own space on the server for things you request. Anything "
                "already in the library is "
                "free to watch and doesn't use it."
            ),
            _text(
                "Open **Quarters** in Spyglass to see how much you've used. Done with "
                "something? Tap **Remove** "
                "there to get the space back."
            ),
            _card(
                "Need more space?",
                "In Quarters, tap **Ask for more space**. The answer will show up in your **Log**.",
            ),
            _warning(
                "Your requests aren't private",
                "Other people on the server can find and watch them, and some apps show "
                "them on the home screen.",
            ),
        ],
    )
    also = "Tailscale and " if vpn else ""
    trouble = ""
    if vpn:
        trouble = (
            "**Nothing loads:** open Tailscale and turn it on. If it has signed you out, sign back in.\n"
            f"**Still nothing:** make sure you see **{d.device}** in Tailscale. If not, redo step 3.\n"
        )
    last = len(numbered)
    extras = Page(
        label="Extras",
        title="Watch on your TV",
        blocks=[
            _card("", f"**Apple TV:** {also}Swiftfin\n**Fire TV or Android TV:** {also}Jellyfin"),
            _text(
                f"Sign in to Tailscale with the same account, then connect the other app "
                f"just like in step {last}."
                if vpn
                else f"Connect the app just like in step {last}."
            ),
            Block(kind="heading", text="If something's not working"),
            _card(
                "",
                f"{trouble}**A movie or show has a problem:** tap **Flare** in Spyglass.\n"
                "**Anything else:** contact your Jellyfin Admin.",
            ),
        ],
    )
    return [cover, *numbered, space, extras]


# The app's night colours (frontend/src/app.css, docs/design.md).
Colour = tuple[int, int, int]
ABYSS: Colour = (7, 17, 28)
DEEP: Colour = (15, 31, 46)
SHALLOW: Colour = (23, 48, 74)
EDGE: Colour = (44, 82, 115)
FOAM: Colour = (230, 240, 246)
MIST: Colour = (163, 184, 200)
BLUE: Colour = (0, 164, 220)
INK: Colour = (3, 18, 29)
GLASS: Colour = (79, 209, 197)
BRASS: Colour = (242, 193, 78)
AMBER: Colour = (42, 36, 19)


class _Draw:
    """Draws one block after another down a page."""

    def __init__(self) -> None:
        self.pdf = pdf = FPDF(unit="pt", format=(WIDTH, HEIGHT))
        pdf.set_auto_page_break(False)
        pdf.set_margin(0)
        pdf.c_margin = 0
        pdf.add_font("nunito", "", ASSETS / "nunito-500.ttf")
        pdf.add_font("nunito", "B", ASSETS / "nunito-800.ttf")
        pdf.add_font("fredoka", "", ASSETS / "fredoka-700.ttf")
        pdf.set_title("Spyglass: getting set up")
        pdf.set_lang("en")
        self.y = 0.0

    def write(
        self,
        text: str,
        size: float,
        colour: Colour = FOAM,
        *,
        x: float = SIDE,
        width: float = INNER,
        bold: bool = False,
        align: str = "L",
        lead: float = 1.38,
        url: str = "",
        dry: bool = False,
    ) -> float:
        """Write (or with `dry`, only measure) wrapped text at the current height. Returns its height."""
        pdf = self.pdf
        pdf.set_font("nunito", "B" if bold else "", size)
        pdf.set_text_color(*colour)
        pdf.set_xy(x, self.y)
        # "--" and "__" would be underline and italics in fpdf2's markup; they can appear in a device name.
        safe = text.replace("--", r"\--").replace("__", r"\__")
        return pdf.multi_cell(
            width,
            size * lead,
            safe,
            align=align,
            markdown=True,
            link=url or None,
            dry_run=dry,
            output="HEIGHT",
        )

    def box(
        self, height: float, fill: Colour | None, *, x: float = SIDE, width: float = INNER, radius: float = 14
    ) -> None:
        pdf = self.pdf
        if fill:
            pdf.set_fill_color(*fill)
        else:
            pdf.set_draw_color(*EDGE)
            pdf.set_line_width(1.5)
        pdf.rect(x, self.y, width, height, "F" if fill else "D", round_corners=True, corner_radius=radius)

    def block(self, b: Block) -> None:
        getattr(self, f"_{b.kind}")(b)

    def _text(self, b: Block, size: float = 17, colour: Colour = FOAM) -> None:
        self.y += self.write(b.text, size, colour, url=b.url) + 12

    def _muted(self, b: Block) -> None:
        self._text(b, 15.5, GLASS if b.url else MIST)

    def _heading(self, b: Block) -> None:
        self.y += 2
        self.y += self.write(b.text, 21, bold=True, lead=1.2) + 9

    def _button(self, b: Block, *, outline: bool = False) -> None:
        height = 48
        self.box(height, None if outline else BLUE, radius=height / 2 - 0.1)
        self.pdf.link(SIDE, self.y, INNER, height, b.url)
        top = self.y
        self.y += (height - 17 * 1.38) / 2
        self.write(b.text, 17, FOAM if outline else INK, bold=True, align="C")
        self.y = top + height + 10

    def _outline(self, b: Block) -> None:
        self._button(b, outline=True)

    def _steps(self, b: Block) -> None:
        pdf = self.pdf
        self.y += 3
        for number, item in enumerate(b.items, 1):
            pdf.set_fill_color(*SHALLOW)
            pdf.ellipse(SIDE, self.y - 2, 29, 29, "F")
            pdf.set_font("nunito", "B", 15)
            pdf.set_text_color(*FOAM)
            pdf.set_xy(SIDE, self.y - 2)
            pdf.cell(29, 29, str(number), align="C")
            self.y += max(self.write(item, 17, x=SIDE + 42, width=INNER - 42), 27) + 11
        self.y += 3

    def _card(self, b: Block, fill: Colour = DEEP, title: Colour = FOAM) -> None:
        inside = {"x": SIDE + 16, "width": INNER - 32}
        heading = self.write(b.title, 16.5, bold=True, dry=True, **inside) + 2 if b.title else 0
        body = self.write(b.text, 16, dry=True, **inside)
        height = heading + body + 24
        self.box(height, fill)
        top = self.y
        self.y += 12
        if b.title:
            self.write(b.title, 16.5, title, bold=True, **inside)
            self.y += heading
        self.write(b.text, 16, **inside)
        self.y = top + height + 11

    def _warning(self, b: Block) -> None:
        self._card(b, AMBER, BRASS)

    def _bubble(self, b: Block) -> None:
        x, width = SIDE + 44, INNER - 44
        height = self.write(b.text, 17, bold=True, x=x + 16, width=width - 32, dry=True) + 26
        self.box(height, BLUE, x=x, width=width)
        top = self.y
        self.y += 13
        self.write(b.text, 17, INK, bold=True, x=x + 16, width=width - 32)
        self.y = top + height + 13

    def _address(self, b: Block) -> None:
        pdf = self.pdf
        size = 16.0
        pdf.set_font("nunito", "B", size)
        while size > 11 and pdf.get_string_width(b.text) > INNER - 24:
            size -= 0.5
            pdf.set_font("nunito", "B", size)
        at = {"align": "C", "border": 0, "wrapmode": "CHAR"}
        pdf.set_xy(SIDE + 12, self.y)
        text = pdf.multi_cell(INNER - 24, size * 1.38, b.text, dry_run=True, output="HEIGHT", **at)
        self.box(text + 24, DEEP, radius=10)
        pdf.set_text_color(*GLASS)
        pdf.set_xy(SIDE + 12, self.y + 12)
        pdf.multi_cell(INNER - 24, size * 1.38, b.text, link=b.url, **at)
        self.y += text + 24 + 13

    def page(self, p: Page) -> None:
        pdf = self.pdf
        pdf.add_page()
        pdf.set_fill_color(*ABYSS)
        pdf.rect(0, 0, WIDTH, HEIGHT, "F")
        if p.cover:
            pdf.image(ASSETS / "guide-sea.png", 0, HEIGHT - 90, WIDTH, 90)
            pdf.image(ASSETS / "guide-icon.png", (WIDTH - 104) / 2, 56, 104, 104)
            pdf.set_font("fredoka", "", 34)
            pdf.set_char_spacing(2)
            pdf.set_text_color(*FOAM)
            pdf.set_xy(0, 172)
            pdf.cell(WIDTH, 44, "SPYGLASS", align="C")
            pdf.set_char_spacing(0)
            self.y = 236
            self.y += self.write(p.title, 28, bold=True, align="C", lead=1.15) + 10
            intro, *rest = p.blocks
            self.y += self.write(intro.text, 17, align="C") + 16
            for b in rest:
                self.block(b)
            return
        self.y = 34
        self.y += self.write(p.label, 14, GLASS if p.label.startswith("Step") else MIST, bold=True) + 4
        self.y += self.write(p.title, 28, bold=True, lead=1.15) + 11
        for b in p.blocks:
            self.block(b)


def pdf(d: Details) -> bytes:
    draw = _Draw()
    for page in pages(d):
        draw.page(page)
    return bytes(draw.pdf.output())
