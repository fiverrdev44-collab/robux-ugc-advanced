"""Native Discord presentation. Every message owns an independent view."""
import asyncio
import re
import discord
from command_security import is_owner

VIOLET, GREEN, AMBER, GRAY = 0x906AFF, 0x39CBA4, 0xF0B455, 0x8D97AB
COLORS = {"Growth": GREEN, "Strategy": GREEN, "Diagnostics": GRAY, "Experiments": AMBER}


def clean(value, limit=100):
    text = " ".join(str(value or "").split()).replace("@","＠").replace("`","’")
    text = re.sub(r"[<>\[\]]", "", text)
    if len(text)>limit:
        text = (text[:limit].rsplit(" ",1)[0] if " " in text[:limit] else "")+"…"
    return discord.utils.escape_markdown(text)


def card(name, text, *, title=None, color=None):
    embed = discord.Embed(title=title, description=text, color=color or COLORS.get(name,VIOLET))
    embed.set_author(name="◆  VANTA 73    /    "+name.upper())
    return embed


def pages(name, rows, count=8):
    """Keep every formatted block atomic. Bound untrusted legacy lines."""
    result, group = [], []
    for line in rows:
        if not line:
            continue
        if len(line.encode("utf-16-le"))>6800:
            line = clean(line,800)
        if group and (len(group)>=count or len(("\n".join(group+[line])).encode("utf-16-le"))>7000):
            result.append(card(name,"\n".join(group)))
            group = []
        group.append(line)
    if group:
        result.append(card(name,"\n".join(group)))
    return result


def supported(ctx):
    return callable(getattr(getattr(ctx,"channel",None),"send",None)) and isinstance(
        getattr(getattr(ctx,"author",None),"id",None),int)


async def expire(view):
    for item in view.children:
        item.disabled = True
    try:
        if getattr(view,"message",None):
            await view.message.edit(view=view)
    except discord.HTTPException:
        pass


class Dashboard(discord.ui.View):
    def __init__(self, uid, panels, private=True):
        super().__init__(timeout=600)
        self.uid, self.private = uid, private
        self.panels = {k:v for k,v in panels.items() if v}
        self.home = self.section = next(iter(self.panels))
        self.lock = asyncio.Lock()
        self.index = 0
        self.controls()

    def controls(self):
        self.clear_items()
        if len(self.panels)>1:
            menu = discord.ui.Select(placeholder="Explore report",options=[
                discord.SelectOption(label=k,default=k==self.section) for k in self.panels])
            async def choose(interaction):
                await self.move(interaction,interaction.data["values"][0])
            menu.callback = choose
            self.add_item(menu)
        actions = ["Back","Next"] if len(self.panels[self.section])>1 else []
        if self.section!=self.home or self.index:
            actions.append("Home")
        for action in actions:
            btn = discord.ui.Button(label=action,style=discord.ButtonStyle.secondary)
            async def click(interaction, name=action, section=self.section):
                await self.move(interaction,name,section)
            btn.callback = click
            self.add_item(btn)

    def embed(self):
        group = self.panels[self.section]
        embed = group[self.index].copy()
        embed.set_footer(text=f"{self.section}    /    {self.index+1} of {len(group)}    ·    Controls expire after 10 min idle")
        return embed

    async def interaction_check(self, interaction):
        if (interaction.user.id==self.uid and not self.is_finished()
                and (not self.private or is_owner(self.uid))):
            return True
        await interaction.response.send_message("This report has expired or belongs to another user.",ephemeral=True)
        return False

    async def move(self, interaction, action, origin=None):
        try:
            await interaction.response.defer()
            async with self.lock:
                if self.is_finished() or (origin and origin!=self.section):
                    return
                if action=="Home":
                    action = self.home
                if action in self.panels:
                    self.section,self.index = action,0
                else:
                    self.index = (self.index+(1 if action=="Next" else -1))%len(self.panels[self.section])
                self.controls()
                await interaction.edit_original_response(embed=self.embed(),view=self)
        except discord.NotFound:
            return

    async def on_timeout(self):
        async with self.lock:
            await expire(self)


async def show(ctx, panels, message=None, files=None, private=True):
    view = Dashboard(ctx.author.id,panels,private)
    kwargs = dict(embed=view.embed(),allowed_mentions=discord.AllowedMentions.none())
    if view.children:
        kwargs["view"] = view
    if message:
        view.message = await message.edit(content=None,attachments=files or [],**kwargs)
    else:
        view.message = await ctx.send(**kwargs)
    return view
