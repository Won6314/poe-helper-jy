# app/pc/shapes.py에서 뽑은 것. 손으로 고치지 않는다: python -m app.pc.check write
$Dto = @{}
$Dto.OverlayFile = [ordered]@{ 'v' = 'int'; 'id' = 'str'; 'ts' = 'str'; 'max_total' = 'int'; 'hide_when_game_closed' = 'bool'; 'slots' = '{str: OverlaySlot}' }
$Dto.OverlaySlot = [ordered]@{ 'id' = 'str'; 'title' = 'str|null'; 'lines' = '[str]'; 'tiles' = '[Tile]'; 'extra' = '[str]'; 'exp' = 'float' }
$Dto.Tile = [ordered]@{ 'k' = 'str'; 'v' = 'str'; 'sub' = 'str|null'; 'tone' = 'good,bad,dim,accent|null' }
$Dto.WindowView = [ordered]@{ 'v' = 'int'; 'id' = 'str'; 'ts' = 'str'; 'header' = 'WindowHeader'; 'paper' = '[PaperSlot]'; 'judge' = 'JudgeView|null'; 'advice' = 'str|null'; 'rune_prices' = 'RunePrices|null'; 'done' = '{str: RequestDone}' }
$Dto.WindowHeader = [ordered]@{ 'character' = 'str'; 'taken_at' = 'str'; 'game_on' = 'bool'; 'res' = '[float|null]'; 'warnings' = '[str]'; 'hotkey' = 'str' }
$Dto.PaperSlot = [ordered]@{ 'slot' = 'str'; 'ko' = 'str'; 'name' = 'str|null'; 'base' = 'str|null'; 'rarity' = 'Normal,Magic,Rare,Unique,Currency,Gem,Other|null'; 'lines' = '[str]'; 'card' = 'SlotCard|null' }
$Dto.SlotCard = [ordered]@{ 'slot' = 'str'; 'title' = 'str'; 'lines' = '[CardLine]'; 'prices_at' = 'str' }
$Dto.CardLine = [ordered]@{ 'kind' = 'mod,head,path,row,note'; 'text' = 'str'; 'side' = 'P,S|null'; 'tier' = 'str|null'; 'value' = 'str|null'; 'tag' = 'str|null' }
$Dto.JudgeView = [ordered]@{ 'title' = 'str'; 'at' = 'str'; 'lines' = '[str]'; 'tiles' = '[Tile]'; 'extra' = '[str]'; 'links' = '[JudgeLink]'; 'card' = '[CardLine]' }
$Dto.JudgeLink = [ordered]@{ 'label' = 'str'; 'url' = 'str'; 'total' = 'int|null' }
$Dto.RunePrices = [ordered]@{ 'at' = 'str'; 'chaos_ex' = 'float|null'; 'divine_ex' = 'float|null'; 'rows' = '[RuneReward]' }
$Dto.RuneReward = [ordered]@{ 'text' = 'str'; 'qty' = '[int]'; 'each_ex' = 'float|null'; 'tag' = 'str|null' }
$Dto.RequestDone = [ordered]@{ 'ok' = 'bool'; 'msg' = 'str'; 'at' = 'str' }
$Dto.WealthView = [ordered]@{ 'v' = 'int'; 'id' = 'str'; 'ts' = 'str'; 'tiles' = '[Tile]'; 'tabs' = '[str]'; 'rows' = '[WealthRow]'; 'days' = '[str]' }
$Dto.WealthRow = [ordered]@{ 'name' = 'str'; 'n' = 'str'; 'value' = 'str' }
$Dto.StashSearches = [ordered]@{ 'v' = 'int'; 'id' = 'str'; 'ts' = 'str'; 'rows' = '[StashSearch]' }
$Dto.StashSearch = [ordered]@{ 'name' = 'str'; 'text' = 'str' }
$Dto.ContentFile = [ordered]@{ 'v' = 'int'; 'run' = 'str|null'; 'ack' = 'str|null'; 'panel' = 'Panel|null' }
$Dto.Panel = [ordered]@{ 'title' = 'str'; 'lines' = '[PanelLine]'; 'progress' = 'float|null'; 'busy' = 'bool'; 'buttons' = '[PanelButton]'; 'choices' = '[PanelChoice]'; 'marks' = '[PanelMark]'; 'anchors' = '[PanelAnchor]'; 'pick' = 'PanelPick|null' }
$Dto.PanelLine = [ordered]@{ 'text' = 'str'; 'tone' = 'good,bad,dim,strong|null' }
$Dto.PanelButton = [ordered]@{ 'id' = 'str'; 'text' = 'str'; 'main' = 'bool' }
$Dto.PanelChoice = [ordered]@{ 'id' = 'str'; 'text' = 'str'; 'note' = 'str'; 'on' = 'bool' }
$Dto.PanelMark = [ordered]@{ 'kind' = 'dot,num,line,text,image'; 'x' = 'float|null'; 'y' = 'float|null'; 'n' = 'int|null'; 'text' = 'str|null'; 'color' = 'str|null'; 'points' = '[(float, float)]'; 'w' = 'float|null'; 'h' = 'float|null'; 'png' = 'str|null' }
$Dto.PanelAnchor = [ordered]@{ 'icon' = 'str'; 'x' = 'float'; 'y' = 'float' }
$Dto.PanelPick = [ordered]@{ 'id' = 'str'; 'text' = 'str' }
$Dto.IsleFile = [ordered]@{ 'v' = 'int'; 'id' = 'int'; 'plans' = 'str' }
$Dto.TempleFile = [ordered]@{ 'v' = 'int'; 'id' = 'str'; 'ts' = 'str'; 'pic' = 'str'; 'view' = 'TempleView|null'; 'say' = 'str|null' }
$Dto.TempleView = [ordered]@{ 'title' = 'str'; 'lines' = '[str]'; 'at' = '(float, float)'; 'marks' = '[PanelMark]' }
$Dto.TreeMarks = [ordered]@{ 'v' = 'int'; 'ts' = 'str'; 'nodes_x' = '[float]'; 'nodes_y' = '[float]'; 'nodes_r' = '[float]'; 'edges_a' = '[int]'; 'edges_b' = '[int]'; 'markers' = '[TreeMark]'; 'counts' = '{str: int}' }
$Dto.TreeMark = [ordered]@{ 'id' = 'int'; 'x' = 'float'; 'y' = 'float'; 't' = 'ClassStart,Keystone,Normal,Notable,OnlyImage,Socket'; 'kind' = 'refund,move,alloc'; 'from' = 'int'; 'to' = 'int'; 'step' = 'int'; 'ko' = 'str' }
$Dto.DeathcapConfig = [ordered]@{ 'v' = 'int'; 'pattern' = 'str'; 'revive_pattern' = 'str'; 'before_ms' = 'int'; 'before_every_ms' = 'int'; 'after' = '[(int, int)]'; 'keep_deaths' = 'int'; 'foreground_only' = 'bool'; 'format' = 'jpg'; 'log' = 'str' }
$Dto.ClipLine = [ordered]@{ 'ts' = 'str'; 'text' = 'str' }
$Dto.StashLine = [ordered]@{ 'ts' = 'str'; 'name' = 'str' }
$Dto.PcRequest = [ordered]@{ 'id' = 'str'; 'ts' = 'str'; 'kind' = 'content,isle'; 'press' = 'PanelPress|null'; 'ask' = 'IsleAsk|null' }
$Dto.PanelPress = [ordered]@{ 'content' = 'expedition'; 'run' = 'str'; 'id' = 'str'; 'op' = 'start,press,end'; 'button' = 'str|null'; 'x' = 'float|null'; 'y' = 'float|null'; 'shift' = '(float, float)|null'; 'cancel' = 'bool' }
$Dto.IsleAsk = [ordered]@{ 'id' = 'int'; 'seed' = 'int'; 'bomb' = '(float, float)'; 'icons' = '[(str, float, float)]'; 'must' = '[int]'; 'n' = 'int'; 'radius_pct' = 'float'; 'reach_pct' = 'float'; 'origin' = '(int, int)'; 'w' = 'int'; 'h' = 'int'; 'wall' = 'str' }
$Dto.PcStateFile = [ordered]@{ 'updated' = 'str'; 'game_up' = 'bool'; 'installed' = 'str'; 'switches' = '{str: bool}'; 'last_error' = 'str|null' }
