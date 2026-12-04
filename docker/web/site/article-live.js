// === article-live.js — «The agent economy, live» dentro de la pestaña Agent Economy ===
// Origen: el <script> de articulo-vivo-site-en.html (artefacto del operador), adaptado
// 2026-09-14 para vivir DENTRO del sitio. Tres adaptaciones, ninguna cosmética:
//
//   1. FICHERO EXTERNO, no innerHTML: los <script> inyectados vía innerHTML no se
//      ejecutan nunca (y sin error en consola). El artículo va estático en index.html y
//      este fichero carga al final del <body>, con el SVG ya en el DOM.
//   2. LAS ANCLAS INTERNAS NO TOCAN EL HASH: el router del sitio enruta por hash y trata
//      cualquier hash desconocido como «vuelve a #map + scrollTo(0,0)». Un clic en la
//      cita [6] que pusiera #av-r6 en la URL resetearía la vista. Interceptamos TODO
//      a[href^="#av-"] dentro del artículo (delegado — un ancla nueva con prefijo av-
//      queda cubierta sola), preventDefault, y scroll por JS. El resaltado de la
//      referencia pulsada va por clase .av-hit (:target no puede disparar sin hash).
//   3. LOS 5 NODOS INSTITUCIONALES NAVEGAN A SU PÁGINA DE BLOQUE REAL (#/map/<slug>,
//      slugs leídos de economy_map.blocks — ahí hay «who's building this», madurez y
//      tensión viva; sus acordeones del artefacto se borraron). Los 5 físicos conservan
//      su acordeón: la decisión de map v2 es que las capas nuevas NO son bloques.
//
// Todo namespaced av-: ids av-*, clases av-*, cero globals compartidos con app.js.

(function () {
  var enRoot = document.getElementById('agent-economy-article');
  var esRoot = document.getElementById('agent-economy-article-es');
  if (!enRoot) return;

  var AV_DET = {
    demanda: { k: 'Layer 0 · the engine', n: 'Demand for intelligence',
      p: 'Not a list of companies: a multiplication. How many agents there are, how many tasks each one does, how much it <b>thinks</b> per task, and how much it spends checking itself. Pushing back against all that are the efficiency gains. Real demand is the subtraction.',
      s: ['Every factor: declared', 'Cancels out of the ordering'], go: 'Read the demand layer' },
    identidad: { k: 'Institution', n: 'Identity and trust',
      p: 'How an agent knows who it is dealing with, and how it proves it is who it says. Without this, two agents cannot do anything together that matters.',
      s: ['Physical bill: silicon with attestation'], go: 'Read the block' },
    memoria: { k: 'Institution', n: 'Memory and context',
      p: 'What an agent remembers and for how long. It is the institutional decision with the most direct physical bill: <b>how an agent remembers is literally a memory purchasing decision</b>.',
      s: ['Physical bill: HBM memory'], go: 'Read the block' },
    pagos: { k: 'Institution · the empty column', n: 'Payments and settlement',
      p: 'How one agent pays another and when that payment is final. <b>It is the only block with no physical bill</b>: a payment consumes no appreciable compute, it consumes ledger capacity, which is abundant. That absence is not a gap: it is an argument.',
      s: ['No physical edge — on purpose'], go: 'Read the block' },
    autonomia: { k: 'Institution', n: 'Autonomy and control',
      p: 'How much an agent can decide on its own and where the limits sit. The more autonomy, the more it deliberates — and deliberation is the fastest-growing line in the compute bill.',
      s: ['Physical bill: reasoning compute'], go: 'Read the block' },
    gobernanza: { k: 'Institution', n: 'Governance and accountability',
      p: 'Who answers when an agent gets it wrong. Its physical bill is the least obvious and the largest: <b>watching claims already made costs more than making them</b>, and it grows with the number of live commitments, not with output.',
      s: ['Physical bill: surveillance compute'], go: 'Read the block' },
    cowos: { k: 'Tight', n: 'Chip assembly',
      p: 'The step that joins the chip and its memory into one package. It is the narrowest point in the whole chain and where the bottleneck has been moving in and out for years. Almost all advanced packaging in the world goes to AI.',
      s: ['Index 1.57', 'Expand: 12–24 months', 'Global scope', 'Derived'], go: 'See the full card' },
    'sitio-c': { k: 'Tight', n: 'Renting space',
      p: 'Not whether the space exists, but whether it can be leased. In the US it is 99% occupied. This is a <b>market</b> constraint, not a physical one — which is why it can ease far faster than the others.',
      s: ['Index 1.62', 'Expand: 9–19 months', 'US scope', 'Measured'], go: 'See the full card' },
    hbm: { k: 'Tight', n: 'HBM memory',
      p: 'The fast memory that feeds AI chips. Sold out through 2026. <b>This is where the number that decides the whole thesis lives</b>, and we do not have it: how much its supply actually grew.',
      s: ['Index 1.70', 'Expand: 18–36 months', 'Global scope', 'Deciding indicator, no data'], go: 'See the full card' },
    'sitio-f': { k: 'Tight · recalibrated', n: 'Powered capacity',
      p: 'The electricity and the buildings already built and plugged in. It looked like the slackest link in the chain until two calculation errors were corrected: we were comparing <b>nameplate</b> capacity against <b>average</b> draw, when what matters is <b>usable</b> capacity against <b>peak</b> draw. Corrected, it joins the tight group.',
      s: ['Index 1.80', 'Range 1.49–1.99', 'Expand: 2–7 years', 'Overlaps the other three'], go: 'See the full card' },
    silicio: { k: 'Slack', n: 'Silicon wafers',
      p: 'Wafers from the most advanced nodes. AI consumes only 11–12% of the total, so there is plenty to reallocate by outbidding. Not the bottleneck, and it will not be within this horizon.',
      s: ['Index 2.73', 'Expand: 24–36 months', 'Global scope', 'Measured'], go: 'See the full card' },
    serving: { k: 'Not a constraint', n: 'The software that serves the models',
      p: 'Improvements in how models are executed. It limits nothing: it <b>relieves</b>. Every advance here subtracts demand from everything above, which is why it sits on the demand side of the map and not the capacity side.',
      s: ['A divisor, not a constraint', 'Improves in weeks'], go: 'Read about efficiency' }
  };

  // Institucionales → route real del router (slugs de economy_map.blocks, NO inventados).
  var AV_ROUTES = {
    identidad: '#/map/identity-trust',
    memoria: '#/map/memory-context',
    pagos: '#/map/payments-settlement',
    autonomia: '#/map/autonomy-control',
    gobernanza: '#/map/governance-accountability'
  };
  // Físicos + demanda/serving → ancla local prefijada (interceptada, sin tocar el hash).
  var AV_LOCAL = {
    demanda: 'av-receta', cowos: 'av-b-ensamblaje', 'sitio-c': 'av-b-asignacion',
    hbm: 'av-b-hbm', 'sitio-f': 'av-b-sitio', silicio: 'av-b-obleas', serving: 'av-receta'
  };

  // ═══ Glosario + side drawer (14-sep) ══════════════════════════════════════
  // Lenguaje llano para lectores no técnicos. Los términos se envuelven en runtime
  // (el HTML fuente queda limpio; el vocabulario vive aquí, en UN sitio). Cada
  // entrada: t = título, d = explicación (HTML simple), rel = términos relacionados.

  var AV_GLOSS = {
    chip: { t: 'Chip', rel: ['wafer', 'packaging', 'accelerator'],
      d: '<p>A small piece of silicon covered in microscopic circuitry — the part that actually computes. Everything else on this map exists to build chips, feed them, house them or power them.</p><p><b>On this map:</b> AI chips are not used alone; they are joined with fast memory into one package (see <b>advanced packaging</b>).</p>',
      ex: [
        { g: 'gb300', n: 'NVIDIA GB300', d: 'the AI chip most of the world queues for — same compute as its predecessor, 50% more memory.' },
        { g: 'mi355x', n: 'AMD MI355X', d: 'the main alternative — and it landed on the same three numbers.' },
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'designs nothing — it manufactures the most advanced chips for both of the above. Different business, same word.' }
      ] },
    wafer: { t: 'Wafer', rel: ['chip', 'fab'],
      d: '<p>A thin, dinner-plate-sized disc of silicon. Chips are printed onto it in a grid, then cut out — like cookies from rolled dough.</p><p><b>On this map:</b> wafers are the raw material of computing, and the surprising finding is that they are the <b>least</b> scarce link: AI uses only 11–12% of the world’s most advanced wafer capacity.</p>' },
    fab: { t: 'Fab (chip factory)', rel: ['wafer', 'chip'],
      d: '<p>Short for <i>fabrication plant</i> — the factory that prints chips onto wafers. The most expensive factories humans build: tens of billions of dollars and over three years each.</p><p><b>On this map:</b> fabs sound like the obvious bottleneck, but they are not — most of their output goes to phones and other products, and that capacity can be bought over to AI faster than building anything new.</p>',
      ex: [
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'the leading-edge fab almost every advanced AI chip is printed in.' },
        { u: 'https://www.samsung.com', n: 'Samsung', d: 'the second player still at the leading edge.' },
        { u: 'https://www.intel.com', n: 'Intel', d: 'the third — fighting its way back into that club.' }
      ] },
    hbm: { t: 'HBM (high-bandwidth memory)', rel: ['dram', 'stacking', 'packaging', 'context'],
      d: '<p>The very fast memory that sits right next to an AI chip. It is a specialised form of DRAM: several memory layers stacked vertically, like floors of a building, connected by tiny holes drilled through the silicon.</p><p><b>On this map:</b> one of the four tight constraints — sold out through 2026 — and the place where the number that decides this whole page’s thesis lives. It is the only memory on the map because it is the only one that binds: the ordinary kinds are covered under <b>DRAM</b>.</p>',
      ex: [
        { u: 'https://www.skhynix.com', n: 'SK hynix', d: 'the current HBM leader.' },
        { u: 'https://www.samsung.com', n: 'Samsung', d: 'the volume giant, fighting for the newest generations.' },
        { u: 'https://www.micron.com', n: 'Micron', d: 'the US maker. These three are the only companies in the world that make it.' }
      ] },
    dram: { t: 'DRAM (conventional memory)', rel: ['hbm', 'stacking', 'wafer'],
      d: '<p>The ordinary working memory in every computer and phone. Cheap, plentiful, and further from the chip than HBM — fine for almost everything, too slow to feed an AI accelerator.</p><p><b>The whole memory family, in one line:</b> a chip keeps a tiny amount of ultra-fast memory on board (cache) · right next to it sits <b>HBM</b> — the tight block on this map · then ordinary DRAM in the servers · then storage (SSDs), huge and slow. Each step outward: bigger, slower, cheaper.</p><p><b>Why it appears on this map at all:</b> HBM is built out of DRAM wafers, and a wafer turned into HBM yields far fewer sellable bits than one left as ordinary memory. Growing HBM <b>shrinks</b> the conventional supply — the same three makers ration between the two.</p>',
      ex: [
        { n: 'SK hynix · Samsung · Micron', d: 'the same three companies that make HBM decide how much of each kind the world gets.' }
      ] },
    stacking: { t: 'Stacking (memory floors)', rel: ['hbm', 'yield', 'heightceiling', 'mrmuf'],
      d: '<p>Piling memory layers on top of each other to make HBM. Stacks are named by floor count — <b>8-Hi, 12-Hi, 16-Hi</b>. Eight floors is standard; twelve and sixteen are coming.</p><p><b>Why it matters:</b> the higher the stack, the more units come out defective — and since August 2026 there is also a hard ceiling on how tall a stack can physically be (see <b>the 775-micron ceiling</b>). The real limit on memory is not making the layers: it is stacking them higher without ruining them, inside a height that no longer gives.</p>' },
    heightceiling: { t: 'The 775-micron ceiling', rel: ['stacking', 'beachfront', 'hybridbonding'],
      d: '<p>The hard height limit of a memory stack: <b>775 microns</b> — about eight times the thickness of a human hair — because the processor wafer sitting beside it is exactly that thick. Under the shared cooling plate, a taller stack would stand proud and the package would not close.</p><p><b>Why it matters:</b> memory could not grow sideways (no room beside the processor — see <b>beachfront</b>) and now cannot grow upward past this line, stated in public by an SK hynix vice-president in August 2026. It caps <em>gigabytes per accelerator</em> — exactly the axis demand has been pushing against. The tool that lifts it (<b>hybrid bonding</b>) is not expected in volume before 2029–2030.</p>' },
    beachfront: { t: 'Beachfront', rel: ['heightceiling', 'packaging', 'hbm'],
      d: '<p>Industry slang for the processor’s usable edge — the perimeter where memory stacks can connect. There is only so much coastline.</p><p><b>Why it matters:</b> it is what limits the <em>number</em> of stacks per accelerator, stuck at eight for two generations. With the sideways route capped by beachfront and the upward route capped at 775 microns, memory is the one link boxed in on both axes.</p>' },
    mrmuf: { t: 'MR-MUF (today’s stacking method)', rel: ['hybridbonding', 'stacking', 'heightceiling'],
      d: '<p>The current way memory floors are joined: microscopic solder balls between the layers, with a protective filler flowed around them. It works — it is how every HBM stack in a data centre was built.</p><p><b>The catch:</b> every layer of solder balls spends height, and height is now the scarce resource. NVIDIA’s entire next accelerator generation will be stacked this way.</p>' },
    hybridbonding: { t: 'Hybrid bonding', rel: ['mrmuf', 'heightceiling', 'hbm4'],
      d: '<p>Joining a stack’s layers directly — copper to copper — without the solder balls between floors, reclaiming the height the balls take up. It is the tool that would lift the 775-micron ceiling.</p><p><b>The catch:</b> it is not coming in time. SK hynix has ruled it out for the next memory generation (HBM4E) and expects it one generation later (HBM5); outside analysts put volume production around 2029–2030. Until then, the ceiling stands.</p>' },
    hbm4: { t: 'HBM4 / HBM4E / HBM5', rel: ['hbm', 'hybridbonding', 'stacking'],
      d: '<p>The next generations of stacked memory, in order. The roadmap point that matters for this map: <b>hybrid bonding is ruled out for HBM4E and expected with HBM5</b> — which means the entire current accelerator cycle gets built inside the 775-micron ceiling, with the old stacking method.</p>' },
    cxmt: { t: 'CXMT', rel: ['hbm', 'dram'],
      d: '<p>China’s memory manufacturer — the would-be <b>fourth supplier</b> of stacked memory, in a market that has exactly three (SK hynix, Samsung, Micron).</p><p><b>Where it stands:</b> small-batch production of stacked memory began in August 2026, alongside a Shanghai listing and plans to devote roughly a fifth of its capacity to the line. But it is building a generation or two behind what a current accelerator needs, and its own schedule has already slipped. A fourth name would break the concentration half this argument rests on — worth watching, not yet worth counting.</p>' },
    kvcache: { t: 'KV cache', rel: ['context', 'hbm', 'moe'],
      d: '<p>The memory a model keeps alive for every token of conversation — the running “so far” of the chat, held next to the chip so the model can attend to it instantly.</p><p><b>Why it matters:</b> it grows with conversation length, it lives in HBM, and it is exactly what the newer attention designs have shrunk — by a factor of eight to fifty depending on the technique. That reduction is one of the two live trends that could break this page’s memory argument.</p>' },
    moe: { t: 'MoE (mixture-of-experts)', rel: ['kvcache', 'hbm', 'context'],
      d: '<p>A way of building models that keeps far more parameters resident in memory but activates only a small fraction of them for each token — an explicit trade of memory for compute.</p><p><b>Why it matters:</b> it pushes memory demand per unit of work <em>up</em>, while KV-cache savings push it <em>down</em>. Right now the two roughly cancel — a tie between two live trends, not a law. If either stops, the memory answer moves.</p>' },
    loadfactor: { t: 'Load factor', rel: ['nameplate', 'redundancy'],
      d: '<p>How steadily a facility draws power: average draw divided by peak draw. Measured at 82–94% in real data centres.</p><p><b>Why it matters:</b> it is the measured number that replaced this map’s worst calibration error — comparing capacity on paper against average use. With real load factors, powered capacity left the “wildly slack” group and joined the tight one.</p>' },
    packaging: { t: 'Advanced packaging (chip assembly)', rel: ['interposer', 'chip', 'hbm', 'yield'],
      d: '<p>The step that joins the compute chip and its memory stacks into a single working part, sitting together on a shared silicon base (the <b>interposer</b>) so they can talk at enormous speed.</p><p><b>Why it exists at all:</b> chips hit a physical size limit — you cannot print them much bigger than a postage stamp. The way around it is to build several smaller pieces and join them so tightly they behave like one chip. That joining became an industry of its own, with its own machines (which have their own waiting lists), its own clean rooms, and its own failure modes: the pieces heat up and expand at different rates, and a warped package is scrap.</p><p><b>On this map:</b> “chip assembly” — the narrowest point in the whole chain, where the bottleneck has moved in and out for years. Nearly all of the world’s advanced packaging goes to AI, which is why expanding it (12–24 months) is the tight group’s fastest physical fix — and still slow.</p>',
      ex: [
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'invented the dominant technique (CoWoS) and does most of the world’s AI assembly — the same company that manufactures the chips.' },
        { u: 'https://www.amkor.com', n: 'Amkor', d: 'the largest independent assembly house (an “OSAT”), now building capacity in the US.' },
        { u: 'https://www.aseglobal.com', n: 'ASE · SPIL', d: 'the world’s biggest OSAT group (SPIL is part of it) — the emerging second supply chain runs through these companies.' }
      ] },
    interposer: { t: 'Interposer', rel: ['packaging'],
      d: '<p>The shared silicon base that the chip and its memory both sit on — think of a very fine cutting board with wiring inside. It is what lets the pieces exchange data at the speed AI needs.</p><p><b>Why it matters:</b> when the assembly heats up, the pieces expand at different rates and can warp. A warped package is scrap — that problem delayed a whole NVIDIA generation in 2024.</p>' },
    yield: { t: 'Yield', rel: ['packaging', 'stacking'],
      d: '<p>Out of every hundred units a factory starts, how many come out working. The silent tax of advanced manufacturing.</p><p><b>Why it matters here:</b> stacking memory higher and joining bigger pieces both make yield worse — which is why “just build more” is slower than it sounds.</p>' },
    gb300: { t: 'NVIDIA B200 / B300 / GB300', rel: ['mi355x', 'hbm', 'accelerator'],
      d: '<p>Two consecutive generations of NVIDIA’s AI system. The striking fact: they compute <b>exactly the same amount</b> — but the newer one carries 50% more memory (192 → 288 gigabytes).</p><p><b>Why it matters:</b> nobody asked for more computing power; they asked for more room to keep things in. That is the clearest sign that what AI work needs is shifting toward memory.</p>' },
    mi355x: { t: 'AMD MI355X', rel: ['gb300', 'hbm'],
      d: '<p>AMD’s competing AI chip — and it landed on the <b>same three numbers</b> as NVIDIA’s GB300: 288 gigabytes of memory, the same compute, the same 1,400 watts.</p><p><b>Why it matters:</b> two design teams that do not talk to each other arriving at the same point suggests the ratio is not a vendor’s choice — it is set by what the work itself needs.</p>' },
    accelerator: { t: 'Accelerator', rel: ['chip', 'gb300'],
      d: '<p>The finished AI “engine”: a compute chip and its memory, packaged together. What people usually mean when they say “an AI chip”.</p>',
      ex: [
        { g: 'gb300', n: 'NVIDIA GB300', d: 'the reference accelerator of 2026.' },
        { g: 'mi355x', n: 'AMD MI355X', d: 'its mirror image from the other design team.' }
      ] },
    context: { t: 'Context (an agent’s working memory)', rel: ['hbm'],
      d: '<p>Everything an AI keeps “in mind” while it works: the conversation so far, the steps it has taken, what it found along the way. The longer the task, the more context it has to hold.</p><p><b>The physical link:</b> context lives in fast memory. An agent that works all day on fifty-step tasks needs far more HBM per unit of work than a chatbot that answers and forgets — that is why agents are pushing the recipe toward memory.</p>' },
    datacentre: { t: 'Data centre', rel: ['colocation', 'warmshells'],
      d: '<p>The building where the computing physically happens: racks of machines, industrial cooling, and an electricity connection the size of a small town’s.</p><p><b>On this map</b> it appears twice, and the distinction matters: whether you can <b>rent space</b> in one (a market problem), and whether the building <b>exists and has power at all</b> (a construction problem measured in years).</p>',
      ex: [
        { n: 'Microsoft · Google · Amazon', d: 'the hyperscalers — big enough to build their own instead of renting.' },
        { u: 'https://www.equinix.com', n: 'Equinix', d: 'the biggest landlord of shared data centres.' },
        { u: 'https://www.digitalrealty.com', n: 'Digital Realty', d: 'the other giant landlord — the source of this map’s 9–19-month signature-to-load lag.' }
      ] },
    colocation: { t: 'Colocation', rel: ['datacentre', 'vacancy'],
      d: '<p>Renting space, power and cooling inside someone else’s data centre instead of building your own — the way most companies get capacity.</p>',
      ex: [
        { u: 'https://www.equinix.com', n: 'Equinix', d: 'the biggest colocation landlord.' },
        { u: 'https://www.digitalrealty.com', n: 'Digital Realty', d: 'the other giant — its earnings calls are where the signature-to-load lag on this map comes from.' }
      ] },
    vacancy: { t: 'Vacancy', rel: ['colocation'],
      d: '<p>The share of data-centre space nobody has leased yet. In the main US markets it is 1.4% — effectively nothing.</p><p><b>The trap:</b> “fully leased” does not mean “full”. Space is signed for long before the chips arrive, so a market can be 99% leased while sitting half empty.</p>' },
    warmshells: { t: '“Warm shells”', rel: ['datacentre'],
      d: '<p>Industry slang for buildings that are finished, powered and cooled — ready for chips to be plugged in. Microsoft’s CEO used the phrase to describe the real bottleneck: not a shortage of chips, but a shortage of places ready to receive them.</p>' },
    nameplate: { t: 'Nameplate capacity', rel: ['redundancy'],
      d: '<p>The capacity written on the label — what a facility could deliver on paper. Real usable capacity is always less, because part of the equipment exists only as backup.</p><p><b>Why it matters:</b> comparing paper capacity against average use was one of the two calculation errors that made electricity look far more abundant than it is. Corrected, powered capacity joined the tight group.</p>' },
    redundancy: { t: 'Redundancy', rel: ['nameplate'],
      d: '<p>Backup systems built in precisely so they are never used — spare power paths, spare cooling. A bank’s data centre doubles everything; an AI training site barely does, because a training run can restart and a bank transfer cannot.</p><p><b>Why it matters:</b> part of the “unused” capacity you hear about is design, not waste.</p>' },
    queue: { t: 'Grid interconnection queue', rel: ['transformer', 'datacentre'],
      d: '<p>The waiting line to plug a large new facility into the electric grid. The grid operator has to study every request, and in some US regions the line now runs past three years.</p><p><b>On this map:</b> it is the main reason powered capacity is the slowest thing to expand — 2 to 7 years.</p>',
      ex: [
        { u: 'https://www.ercot.com', n: 'ERCOT', d: 'the Texas grid operator — its “large load” queue is the canonical example of the wait.' },
        { u: 'https://www.dominionenergy.com', n: 'Dominion', d: 'the utility serving the world’s densest data-centre corridor (Northern Virginia), with multi-year waits.' }
      ] },
    transformer: { t: 'Transformer (electrical)', rel: ['queue'],
      d: '<p>The heavy grid equipment that steps electricity down to usable voltage. Not the AI kind of “transformer” — the tonnes-of-steel-and-copper kind, with delivery times that have reached five years.</p>' },
    attestation: { t: 'Attestation', rel: ['chip'],
      d: '<p>A chip proving, cryptographically, exactly what code it is running — so a stranger’s system can trust an agent without phoning anyone.</p><p><b>On this map:</b> it is the physical bill of identity: trust between agents ultimately costs specialised silicon.</p>' },
    ledger: { t: 'Ledger', rel: [],
      d: '<p>The record where a payment becomes final. Money between machines is, physically, just entries in a ledger — which is why payments is the one block on this map with almost no physical bill: recording entries is cheap and abundant.</p>' },
    index: { t: 'The tightness index', rel: ['hbm', 'packaging'],
      d: '<p>The number on each block of the map. It combines how much room is left (capacity ÷ use) with how fast capacity is growing. <b>Lower = binds sooner.</b></p><p>Four constraints sit between 1.57 and 1.80 — so close their error bars overlap, which is why this page refuses to crown one “the” bottleneck. Wafers sit alone at 2.73.</p><p>The colour code follows the same scale: violet = tight, grey = slack.</p>' }
  };

  // Frases → entrada. Orden: más larga primero (para que «advanced packaging» gane a
  // «packaging» y «data centre» a «centre»). \b en ambos lados; case-sensitive para
  // siglas y modelos, variantes explícitas para palabras.
  var AV_TERMS = [
    ['advanced packaging', 'packaging'],
    ['chip assembly', 'packaging'],
    ['interconnection queue', 'queue'],
    ['warm shells', 'warmshells'],
    ['data centres?|data centers?', 'datacentre'],
    ['colocation', 'colocation'],
    ['attestation', 'attestation'],
    ['interposers?', 'interposer'],
    ['transformers?', 'transformer'],
    ['redundancy', 'redundancy'],
    ['nameplate', 'nameplate'],
    ['vacancy', 'vacancy'],
    ['tightness index', 'index'],
    ['accelerators?', 'accelerator'],
    ['mixture-of-experts|MoE', 'moe'],
    ['hybrid bonding', 'hybridbonding'],
    ['775[- ]micron(?:s)?', 'heightceiling'],
    ['solder balls', 'mrmuf'],
    ['MR-MUF', 'mrmuf'],
    ['KV cache', 'kvcache'],
    ['load factors?', 'loadfactor'],
    ['beachfront', 'beachfront'],
    ['grid queue', 'queue'],
    ['warpage|warped|warps', 'interposer'],
    ['CoWoS', 'packaging'],
    ['CXMT', 'cxmt'],
    ['HBM4E|HBM4|HBM5|HBM3E', 'hbm4'],
    ['conventional memory|ordinary memory|DRAM', 'dram'],
    ['8-Hi|12-Hi|16-Hi', 'stacking'],
    ['stacking|stacked|stacks?', 'stacking'],
    ['assembly', 'packaging'],
    ['ledger', 'ledger'],
    ['context', 'context'],
    ['yield', 'yield'],
    ['wafers?|Wafers?', 'wafer'],
    ['fabs?', 'fab'],
    ['chips?', 'chip'],
    ['GB300|B300|B200|Blackwell', 'gb300'],
    ['MI355X', 'mi355x'],
    ['HBM', 'hbm']
  ];
  // ═══ Paquete ES (17-sep): mismo esquema que el EN — DET (panel del mapa),
  // GLOSS (glosario), TERMS (disparadores sobre la prosa ES), UI (rótulos).
  // Las cifras son las MISMAS del modelo; solo cambia el idioma. Enlaces externos:
  // mismos dominios oficiales raíz que el EN.

  var AV_DET_ES = {
    demanda: { k: 'Capa 0 · el motor', n: 'Demanda de inteligencia',
      p: 'No es una lista de empresas: es una multiplicación. Cuántos agentes hay, cuántas tareas hace cada uno, cuánto <b>piensa</b> por tarea, y cuánto gasta en comprobarse a sí mismo. Empujando en contra están las ganancias de eficiencia. La demanda real es la resta.',
      s: ['Cada factor: declarado', 'Se cancela del ordenamiento'], go: 'Leer la capa de demanda' },
    identidad: { k: 'Institución', n: 'Identidad y confianza',
      p: 'Cómo un agente sabe con quién trata, y cómo prueba que es quien dice ser. Sin esto, dos agentes no pueden hacer juntos nada que importe.',
      s: ['Factura física: silicio con atestación'], go: 'Leer el bloque' },
    memoria: { k: 'Institución', n: 'Memoria y contexto',
      p: 'Qué recuerda un agente y por cuánto tiempo. Es la decisión institucional con la factura física más directa: <b>cómo recuerda un agente es literalmente una decisión de compra de memoria</b>.',
      s: ['Factura física: memoria HBM'], go: 'Leer el bloque' },
    pagos: { k: 'Institución · la columna vacía', n: 'Pagos y liquidación',
      p: 'Cómo un agente le paga a otro y cuándo ese pago es final. <b>Es el único bloque sin factura física</b>: un pago no consume cómputo apreciable, consume capacidad contable, que es abundante. Esa ausencia no es un hueco: es un argumento.',
      s: ['Sin arista física — a propósito'], go: 'Leer el bloque' },
    autonomia: { k: 'Institución', n: 'Autonomía y control',
      p: 'Cuánto puede decidir un agente por su cuenta y dónde están los límites. A más autonomía, más delibera — y la deliberación es la línea que más rápido crece en la factura de cómputo.',
      s: ['Factura física: cómputo de razonamiento'], go: 'Leer el bloque' },
    gobernanza: { k: 'Institución', n: 'Gobernanza y rendición de cuentas',
      p: 'Quién responde cuando un agente se equivoca. Su factura física es la menos obvia y la más grande: <b>vigilar afirmaciones ya hechas cuesta más que hacerlas</b>, y crece con el número de compromisos vivos, no con la producción.',
      s: ['Factura física: cómputo de vigilancia'], go: 'Leer el bloque' },
    cowos: { k: 'Apretado', n: 'Ensamblaje de chips',
      p: 'El paso que une el chip y su memoria en un solo paquete. Es el punto más estrecho de toda la cadena y por donde el cuello de botella lleva años entrando y saliendo. Casi todo el empaquetado avanzado del mundo va a IA.',
      s: ['Índice 1.57', 'Expandir: 12–24 meses', 'Ámbito global', 'Derivada'], go: 'Ver la ficha completa' },
    'sitio-c': { k: 'Apretado', n: 'Espacio en alquiler',
      p: 'No si el espacio existe, sino si se puede alquilar. En EE. UU. está al 99% de ocupación. Es una restricción de <b>mercado</b>, no física — y por eso puede aflojar mucho más rápido que las otras.',
      s: ['Índice 1.62', 'Expandir: 9–19 meses', 'Ámbito EE. UU.', 'Medida'], go: 'Ver la ficha completa' },
    hbm: { k: 'Apretado', n: 'Memoria HBM',
      p: 'La memoria rápida que alimenta los chips de IA. Agotada hasta 2026 incluido. <b>Aquí vive el número que decide la tesis entera</b>, y no lo tenemos: cuánto creció de verdad su oferta.',
      s: ['Índice 1.70', 'Expandir: 18–36 meses', 'Ámbito global', 'Indicador decisivo, sin dato'], go: 'Ver la ficha completa' },
    'sitio-f': { k: 'Apretado · recalibrado', n: 'Capacidad eléctrica',
      p: 'La electricidad y los edificios ya construidos y enchufados. Parecía el eslabón más holgado de la cadena hasta que se corrigieron dos errores de cálculo: comparábamos capacidad <b>nominal</b> contra consumo <b>medio</b>, cuando lo que importa es capacidad <b>utilizable</b> contra consumo <b>pico</b>. Corregido, se une al grupo apretado.',
      s: ['Índice 1.80', 'Rango 1.49–1.99', 'Expandir: 2–7 años', 'Solapa a las otras tres'], go: 'Ver la ficha completa' },
    silicio: { k: 'Holgado', n: 'Obleas de silicio',
      p: 'Obleas de los nodos más avanzados. La IA consume solo el 11–12% del total, así que hay mucho que reasignar pujando más. No es el cuello de botella, y no lo será dentro de este horizonte.',
      s: ['Índice 2.73', 'Expandir: 24–36 meses', 'Ámbito global', 'Medida'], go: 'Ver la ficha completa' },
    serving: { k: 'No es restricción', n: 'El software que sirve los modelos',
      p: 'Mejoras en cómo se ejecutan los modelos. No limita nada: <b>alivia</b>. Cada avance aquí resta demanda a todo lo de arriba, y por eso está en el lado de la demanda del mapa y no en el de la capacidad.',
      s: ['Un divisor, no una restricción', 'Mejora en semanas'], go: 'Leer sobre la eficiencia' }
  };

  var AV_LOCAL_ES = {
    demanda: 'av-receta-es', cowos: 'av-b-ensamblaje-es', 'sitio-c': 'av-b-asignacion-es',
    hbm: 'av-b-hbm-es', 'sitio-f': 'av-b-sitio-es', silicio: 'av-b-obleas-es', serving: 'av-receta-es'
  };

  var AV_GLOSS_ES = {
    chip: { t: 'Chip', rel: ['wafer', 'packaging', 'accelerator'],
      d: '<p>Una pieza pequeña de silicio cubierta de circuitos microscópicos — la parte que de verdad computa. Todo lo demás de este mapa existe para construir chips, alimentarlos, alojarlos o darles electricidad.</p><p><b>En este mapa:</b> los chips de IA no se usan solos; se unen con memoria rápida en un solo paquete (ver <b>empaquetado avanzado</b>).</p>',
      ex: [
        { g: 'gb300', n: 'NVIDIA GB300', d: 'el chip de IA por el que hace cola medio mundo — el mismo cómputo que su predecesor, 50% más de memoria.' },
        { g: 'mi355x', n: 'AMD MI355X', d: 'la alternativa principal — y aterrizó en los mismos tres números.' },
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'no diseña nada — fabrica los chips más avanzados para los dos de arriba. Otro negocio, la misma palabra.' }
      ] },
    wafer: { t: 'Oblea', rel: ['chip', 'fab'],
      d: '<p>Un disco fino de silicio del tamaño de un plato. Los chips se imprimen encima en cuadrícula y luego se recortan — como galletas de una masa estirada.</p><p><b>En este mapa:</b> las obleas son la materia prima del cómputo, y el hallazgo sorprendente es que son el eslabón <b>menos</b> escaso: la IA usa solo el 11–12% de la capacidad mundial de obleas más avanzada.</p>' },
    fab: { t: 'Fab (fábrica de chips)', rel: ['wafer', 'chip'],
      d: '<p>La fábrica que imprime chips sobre obleas. Las fábricas más caras que construye el ser humano: decenas de miles de millones de dólares y más de tres años cada una.</p><p><b>En este mapa:</b> las fabs suenan al cuello de botella obvio, pero no lo son — la mayor parte de su producción va a teléfonos y otros productos, y esa capacidad puede comprarse para IA más rápido que construir nada nuevo.</p>',
      ex: [
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'la fab puntera donde se imprime casi todo chip de IA avanzado.' },
        { u: 'https://www.samsung.com', n: 'Samsung', d: 'el segundo jugador que sigue en la vanguardia.' },
        { u: 'https://www.intel.com', n: 'Intel', d: 'el tercero — peleando por volver a ese club.' }
      ] },
    hbm: { t: 'HBM (memoria de alto ancho de banda)', rel: ['dram', 'stacking', 'packaging', 'context'],
      d: '<p>La memoria rapidísima que va pegada al chip de IA. Es una forma especializada de DRAM: varias capas de memoria apiladas en vertical, como pisos de un edificio, conectadas por agujeros diminutos perforados a través del silicio.</p><p><b>En este mapa:</b> una de las cuatro restricciones apretadas — agotada hasta 2026 incluido — y el sitio donde vive el número que decide la tesis de esta página. Es la única memoria del mapa porque es la única que aprieta: las clases corrientes van bajo <b>DRAM</b>.</p>',
      ex: [
        { u: 'https://www.skhynix.com', n: 'SK hynix', d: 'el líder actual del HBM.' },
        { u: 'https://www.samsung.com', n: 'Samsung', d: 'el gigante del volumen, peleando por las generaciones más nuevas.' },
        { u: 'https://www.micron.com', n: 'Micron', d: 'el fabricante estadounidense. Estas tres son las únicas empresas del mundo que la hacen.' }
      ] },
    dram: { t: 'DRAM (memoria convencional)', rel: ['hbm', 'stacking', 'wafer'],
      d: '<p>La memoria de trabajo corriente de todo ordenador y teléfono. Barata, abundante, y más lejos del chip que la HBM — vale para casi todo, demasiado lenta para alimentar un acelerador de IA.</p><p><b>La familia de memorias entera, en una línea:</b> un chip guarda una cantidad diminuta de memoria ultrarrápida a bordo (caché) · pegada a él va la <b>HBM</b> — el bloque apretado de este mapa · luego la DRAM corriente de los servidores · luego el almacenamiento (SSD), enorme y lento. Cada paso hacia fuera: más grande, más lento, más barato.</p><p><b>Por qué aparece en este mapa:</b> la HBM se construye con obleas de DRAM, y una oblea convertida en HBM rinde muchos menos bits vendibles que una dejada como memoria corriente. Hacer crecer la HBM <b>encoge</b> la oferta convencional — los mismos tres fabricantes racionan entre las dos.</p>',
      ex: [
        { n: 'SK hynix · Samsung · Micron', d: 'las mismas tres empresas que hacen HBM deciden cuánta de cada clase recibe el mundo.' }
      ] },
    stacking: { t: 'Apilado (pisos de memoria)', rel: ['hbm', 'yield', 'heightceiling', 'mrmuf'],
      d: '<p>Amontonar capas de memoria una sobre otra para hacer HBM. Las pilas se nombran por número de pisos — <b>8-Hi, 12-Hi, 16-Hi</b>. Ocho pisos es el estándar; doce y dieciséis vienen de camino.</p><p><b>Por qué importa:</b> cuanto más alta la pila, más unidades salen defectuosas — y desde agosto de 2026 hay además un techo duro a la altura física de una pila (ver <b>el techo de 775 micras</b>). El límite real de la memoria no es fabricar las capas: es apilarlas más alto sin arruinarlas, dentro de una altura que ya no da más.</p>' },
    heightceiling: { t: 'El techo de 775 micras', rel: ['stacking', 'beachfront', 'hybridbonding'],
      d: '<p>El límite duro de altura de una pila de memoria: <b>775 micras</b> — unas ocho veces el grosor de un pelo humano — porque la oblea del procesador que va al lado tiene exactamente ese grosor. Bajo la placa de refrigeración compartida, una pila más alta sobresaldría y el paquete no cerraría.</p><p><b>Por qué importa:</b> la memoria no podía crecer a lo ancho (no hay sitio junto al procesador — ver <b>beachfront</b>) y ahora no puede crecer hacia arriba más allá de esta línea, declarada en público por un vicepresidente de SK hynix en agosto de 2026. Limita los <em>gigabytes por acelerador</em> — exactamente el eje contra el que empuja la demanda. La herramienta que lo levanta (la <b>unión híbrida</b>) no se espera en volumen antes de 2029–2030.</p>' },
    beachfront: { t: 'Beachfront (el borde útil)', rel: ['heightceiling', 'packaging', 'hbm'],
      d: '<p>Jerga de la industria para el borde útil del procesador — el perímetro donde pueden conectarse pilas de memoria. Hay la costa que hay.</p><p><b>Por qué importa:</b> es lo que limita el <em>número</em> de pilas por acelerador, atascado en ocho desde hace dos generaciones. Con la ruta lateral tapada por el borde y la vertical tapada en 775 micras, la memoria es el único eslabón encajonado en ambos ejes.</p>' },
    mrmuf: { t: 'MR-MUF (el apilado de hoy)', rel: ['hybridbonding', 'stacking', 'heightceiling'],
      d: '<p>La forma actual de unir los pisos de memoria: microesferas de soldadura entre las capas, con un relleno protector alrededor. Funciona — así se construyó cada pila de HBM que hay en un centro de datos.</p><p><b>La pega:</b> cada capa de esferas gasta altura, y la altura es ahora el recurso escaso. La próxima generación entera de aceleradores de NVIDIA se apilará así.</p>' },
    hybridbonding: { t: 'Unión híbrida', rel: ['mrmuf', 'heightceiling', 'hbm4'],
      d: '<p>Unir las capas de una pila directamente — cobre con cobre — sin las esferas de soldadura entre pisos, recuperando la altura que las esferas ocupan. Es la herramienta que levantaría el techo de 775 micras.</p><p><b>La pega:</b> no llega a tiempo. SK hynix la ha descartado para la próxima generación de memoria (HBM4E) y la espera una generación después (HBM5); los analistas externos sitúan la producción en volumen hacia 2029–2030. Hasta entonces, el techo se queda.</p>' },
    hbm4: { t: 'HBM4 / HBM4E / HBM5', rel: ['hbm', 'hybridbonding', 'stacking'],
      d: '<p>Las próximas generaciones de memoria apilada, en orden. El punto de la hoja de ruta que importa para este mapa: <b>la unión híbrida está descartada para HBM4E y se espera con HBM5</b> — lo que significa que el ciclo actual entero de aceleradores se construye dentro del techo de 775 micras, con el método de apilado viejo.</p>' },
    cxmt: { t: 'CXMT', rel: ['hbm', 'dram'],
      d: '<p>El fabricante chino de memoria — el aspirante a <b>cuarto proveedor</b> de memoria apilada, en un mercado que tiene exactamente tres (SK hynix, Samsung, Micron).</p><p><b>Dónde está:</b> producción en lotes pequeños de memoria apilada desde agosto de 2026, salida a bolsa en Shanghái y planes de dedicar en torno a una quinta parte de su capacidad a la línea. Pero fabrica una generación o dos por detrás de lo que necesita un acelerador actual, y su propio calendario ya se ha retrasado. Un cuarto nombre rompería la concentración en la que descansa media tesis — para vigilar, todavía no para contar.</p>' },
    kvcache: { t: 'KV cache', rel: ['context', 'hbm', 'moe'],
      d: '<p>La memoria que un modelo mantiene viva por cada token de conversación — el "hasta aquí" corriente del chat, guardado junto al chip para poder atenderlo al instante.</p><p><b>Por qué importa:</b> crece con la longitud de la conversación, vive en HBM, y es exactamente lo que los diseños de atención más nuevos han encogido — por un factor de ocho a cincuenta según la técnica. Esa reducción es una de las dos tendencias vivas que podrían romper el argumento de memoria de esta página.</p>' },
    moe: { t: 'MoE (mezcla de expertos)', rel: ['kvcache', 'hbm', 'context'],
      d: '<p>Una forma de construir modelos que mantiene muchos más parámetros residentes en memoria pero activa solo una fracción pequeña por token — un trueque explícito de memoria por cómputo.</p><p><b>Por qué importa:</b> empuja la demanda de memoria por unidad de trabajo hacia <em>arriba</em>, mientras el ahorro del KV cache la empuja hacia <em>abajo</em>. Ahora mismo las dos más o menos se cancelan — un empate entre dos tendencias vivas, no una ley. Si una para, la respuesta de la memoria se mueve.</p>' },
    loadfactor: { t: 'Factor de carga', rel: ['nameplate', 'redundancy'],
      d: '<p>Cuán estable es el consumo eléctrico de una instalación: consumo medio dividido por consumo pico. Medido en 82–94% en centros de datos reales.</p><p><b>Por qué importa:</b> es el número medido que sustituyó al peor error de calibración de este mapa — comparar capacidad sobre el papel contra uso medio. Con factores de carga reales, la capacidad eléctrica salió del grupo "holgadísimo" y entró en el apretado.</p>' },
    packaging: { t: 'Empaquetado avanzado (ensamblaje de chips)', rel: ['interposer', 'chip', 'hbm', 'yield'],
      d: '<p>El paso que une el chip de cómputo y sus pilas de memoria en una sola pieza funcional, sentados juntos sobre una base compartida de silicio (el <b>interposer</b>) para hablarse a velocidad enorme.</p><p><b>Por qué existe siquiera:</b> los chips chocaron con un límite físico de tamaño — no se pueden imprimir mucho más grandes que un sello de correos. La salida es construir varias piezas más pequeñas y unirlas tan apretadas que se comportan como un solo chip. Esa unión se volvió una industria propia, con sus propias máquinas (que tienen sus propias listas de espera), sus salas limpias, y sus modos de fallo: las piezas se calientan y se dilatan a ritmos distintos, y un paquete alabeado es chatarra.</p><p><b>En este mapa:</b> "ensamblaje de chips" — el punto más estrecho de toda la cadena, por donde el cuello de botella lleva años entrando y saliendo. Casi todo el empaquetado avanzado del mundo va a IA, y por eso expandirlo (12–24 meses) es el arreglo físico más rápido del grupo apretado — y aun así lento.</p>',
      ex: [
        { u: 'https://www.tsmc.com', n: 'TSMC', d: 'inventó la técnica dominante (CoWoS) y hace la mayor parte del ensamblaje de IA del mundo — la misma empresa que fabrica los chips.' },
        { u: 'https://www.amkor.com', n: 'Amkor', d: 'la mayor casa de ensamblaje independiente (una "OSAT"), ahora construyendo capacidad en EE. UU.' },
        { u: 'https://www.aseglobal.com', n: 'ASE · SPIL', d: 'el mayor grupo OSAT del mundo (SPIL es parte de él) — la segunda cadena de suministro emergente pasa por estas empresas.' }
      ] },
    interposer: { t: 'Interposer', rel: ['packaging'],
      d: '<p>La base compartida de silicio sobre la que van el chip y su memoria — piensa en una tabla de cortar finísima con cableado dentro. Es lo que deja a las piezas intercambiar datos a la velocidad que la IA necesita.</p><p><b>Por qué importa:</b> cuando el conjunto se calienta, las piezas se dilatan a ritmos distintos y puede alabearse. Un paquete alabeado es chatarra — ese problema retrasó una generación entera de NVIDIA en 2024.</p>' },
    yield: { t: 'Rendimiento (yield)', rel: ['packaging', 'stacking'],
      d: '<p>De cada cien unidades que una fábrica empieza, cuántas salen funcionando. El impuesto silencioso de la fabricación avanzada.</p><p><b>Por qué importa aquí:</b> apilar memoria más alto y unir piezas más grandes empeoran el rendimiento — y por eso "fabricar más y ya" es más lento de lo que suena.</p>' },
    gb300: { t: 'NVIDIA B200 / B300 / GB300', rel: ['mi355x', 'hbm', 'accelerator'],
      d: '<p>Dos generaciones consecutivas del sistema de IA de NVIDIA. El dato llamativo: computan <b>exactamente lo mismo</b> — pero la nueva lleva 50% más memoria (192 → 288 gigabytes).</p><p><b>Por qué importa:</b> nadie pidió más potencia de cálculo; pidieron más sitio donde guardar cosas. Es la señal más clara de que lo que necesita el trabajo de IA se está moviendo hacia la memoria.</p>' },
    mi355x: { t: 'AMD MI355X', rel: ['gb300', 'hbm'],
      d: '<p>El chip de IA rival de AMD — y aterrizó en <b>los mismos tres números</b> que la GB300 de NVIDIA: 288 gigabytes de memoria, el mismo cómputo, los mismos 1,400 vatios.</p><p><b>Por qué importa:</b> dos equipos de diseño que no se hablan llegando al mismo punto sugiere que el cociente no lo elige el fabricante — lo fija lo que el trabajo necesita.</p>' },
    accelerator: { t: 'Acelerador', rel: ['chip', 'gb300'],
      d: '<p>El "motor" de IA terminado: un chip de cómputo y su memoria, empaquetados juntos. Lo que la gente suele querer decir con "un chip de IA".</p>',
      ex: [
        { g: 'gb300', n: 'NVIDIA GB300', d: 'el acelerador de referencia de 2026.' },
        { g: 'mi355x', n: 'AMD MI355X', d: 'su imagen especular del otro equipo de diseño.' }
      ] },
    context: { t: 'Contexto (la memoria de trabajo de un agente)', rel: ['hbm'],
      d: '<p>Todo lo que una IA mantiene "en mente" mientras trabaja: la conversación hasta ahora, los pasos que ha dado, lo que encontró por el camino. Cuanto más larga la tarea, más contexto tiene que sostener.</p><p><b>El vínculo físico:</b> el contexto vive en memoria rápida. Un agente que trabaja todo el día en tareas de cincuenta pasos necesita mucha más HBM por unidad de trabajo que un chatbot que responde y olvida — por eso los agentes empujan la receta hacia la memoria.</p>' },
    datacentre: { t: 'Centro de datos', rel: ['colocation', 'warmshells'],
      d: '<p>El edificio donde el cómputo ocurre físicamente: filas de máquinas, refrigeración industrial, y una conexión eléctrica del tamaño de la de un pueblo.</p><p><b>En este mapa</b> aparece dos veces, y la distinción importa: si puedes <b>alquilar espacio</b> en uno (un problema de mercado), y si el edificio <b>existe y tiene electricidad</b> siquiera (un problema de construcción que se mide en años).</p>',
      ex: [
        { n: 'Microsoft · Google · Amazon', d: 'los hiperescaladores — lo bastante grandes para construirse los suyos en vez de alquilar.' },
        { u: 'https://www.equinix.com', n: 'Equinix', d: 'el mayor casero de centros de datos compartidos.' },
        { u: 'https://www.digitalrealty.com', n: 'Digital Realty', d: 'el otro casero gigante — la fuente del retardo firma-a-carga de 9–19 meses de este mapa.' }
      ] },
    colocation: { t: 'Colocación', rel: ['datacentre', 'vacancy'],
      d: '<p>Alquilar espacio, electricidad y refrigeración dentro del centro de datos de otro en vez de construir el tuyo — la forma en que la mayoría de las empresas consigue capacidad.</p>',
      ex: [
        { u: 'https://www.equinix.com', n: 'Equinix', d: 'el mayor casero de colocación.' },
        { u: 'https://www.digitalrealty.com', n: 'Digital Realty', d: 'el otro gigante — de sus llamadas de resultados sale el retardo firma-a-carga de este mapa.' }
      ] },
    vacancy: { t: 'Vacancia', rel: ['colocation'],
      d: '<p>La parte del espacio de centro de datos que nadie ha alquilado todavía. En los mercados principales de EE. UU. es del 1.4% — prácticamente nada.</p><p><b>La trampa:</b> "todo alquilado" no significa "lleno". El espacio se firma mucho antes de que lleguen los chips, así que un mercado puede estar al 99% alquilado y medio vacío.</p>' },
    warmshells: { t: '«Naves listas» (warm shells)', rel: ['datacentre'],
      d: '<p>Jerga de la industria para edificios terminados, con electricidad y refrigeración — listos para enchufar chips. El consejero delegado de Microsoft usó la frase para describir el cuello de botella real: no una escasez de chips, sino una escasez de sitios listos para recibirlos.</p>' },
    nameplate: { t: 'Capacidad nominal', rel: ['redundancy'],
      d: '<p>La capacidad escrita en la etiqueta — lo que una instalación podría entregar sobre el papel. La capacidad utilizable real siempre es menor, porque parte del equipo existe solo como respaldo.</p><p><b>Por qué importa:</b> comparar capacidad de papel contra uso medio fue uno de los dos errores de cálculo que hicieron que la electricidad pareciera mucho más abundante de lo que es. Corregido, la capacidad eléctrica entró en el grupo apretado.</p>' },
    redundancy: { t: 'Redundancia', rel: ['nameplate'],
      d: '<p>Sistemas de respaldo construidos precisamente para no usarse — rutas de electricidad de repuesto, refrigeración de repuesto. El centro de datos de un banco lo duplica todo; un sitio de entrenamiento de IA apenas, porque un entrenamiento se puede reiniciar y una transferencia bancaria no.</p><p><b>Por qué importa:</b> parte de la capacidad "sin usar" de la que se oye hablar es diseño, no despilfarro.</p>' },
    queue: { t: 'Cola de conexión a la red', rel: ['transformer', 'datacentre'],
      d: '<p>La fila de espera para enchufar una instalación nueva grande a la red eléctrica. El operador de la red tiene que estudiar cada solicitud, y en algunas regiones de EE. UU. la fila pasa ya de tres años.</p><p><b>En este mapa:</b> es la razón principal de que la capacidad eléctrica sea lo más lento de expandir — de 2 a 7 años.</p>',
      ex: [
        { u: 'https://www.ercot.com', n: 'ERCOT', d: 'el operador de la red de Texas — su cola de "cargas grandes" es el ejemplo canónico de la espera.' },
        { u: 'https://www.dominionenergy.com', n: 'Dominion', d: 'la eléctrica del corredor de centros de datos más denso del mundo (Virginia del Norte), con esperas de años.' }
      ] },
    transformer: { t: 'Transformador (eléctrico)', rel: ['queue'],
      d: '<p>El equipo pesado de la red que baja la electricidad a voltaje utilizable. No el "transformer" de la IA — el de toneladas de acero y cobre, con plazos de entrega que han llegado a cinco años.</p>' },
    attestation: { t: 'Atestación', rel: ['chip'],
      d: '<p>Un chip probando, criptográficamente, exactamente qué código está ejecutando — para que el sistema de un desconocido pueda fiarse de un agente sin llamar a nadie.</p><p><b>En este mapa:</b> es la factura física de la identidad: la confianza entre agentes cuesta, al final, silicio especializado.</p>' },
    ledger: { t: 'Libro contable', rel: [],
      d: '<p>El registro donde un pago se vuelve final. El dinero entre máquinas es, físicamente, asientos en un libro — y por eso pagos es el único bloque de este mapa casi sin factura física: registrar asientos es barato y abundante.</p>' },
    index: { t: 'El índice de holgura', rel: ['hbm', 'packaging'],
      d: '<p>El número de cada bloque del mapa. Combina cuánto margen queda (capacidad ÷ uso) con la velocidad a la que crece la capacidad. <b>Menor = aprieta antes.</b></p><p>Cuatro restricciones caen entre 1.57 y 1.80 — tan cerca que sus barras de error se solapan, y por eso esta página se niega a coronar a una como "el" cuello de botella. Las obleas quedan solas en 2.73.</p><p>El código de color sigue la misma escala: violeta = apretado, gris = holgado.</p>' }
  };

  // Disparadores ES — casados con la prosa ES real. Más largo primero.
  var AV_TERMS_ES = [
    ['empaquetado avanzado', 'packaging'],
    ['ensamblaje de chips', 'packaging'],
    ['cola de conexión a la red|cola de conexión|cola de la red|cola de red', 'queue'],
    ['naves listas', 'warmshells'],
    ['centros? de datos', 'datacentre'],
    ['colocación', 'colocation'],
    ['atestación', 'attestation'],
    ['índice de holgura', 'index'],
    ['interposers?', 'interposer'],
    ['transformadores?', 'transformer'],
    ['redundancia', 'redundancy'],
    ['capacidad nominal', 'nameplate'],
    ['vacancia', 'vacancy'],
    ['aceleradores?', 'accelerator'],
    ['mezcla de expertos|MoE', 'moe'],
    ['unión híbrida', 'hybridbonding'],
    ['775[- ]micras', 'heightceiling'],
    ['microesferas de soldadura', 'mrmuf'],
    ['MR-MUF', 'mrmuf'],
    ['KV cache', 'kvcache'],
    ['factor(?:es)? de carga', 'loadfactor'],
    ['beachfront', 'beachfront'],
    ['se alabea|alabeado|alabeo', 'interposer'],
    ['CoWoS', 'packaging'],
    ['CXMT', 'cxmt'],
    ['HBM4E|HBM4|HBM5|HBM3E', 'hbm4'],
    ['memoria corriente|memoria convencional|DRAM', 'dram'],
    ['8-Hi|12-Hi|16-Hi', 'stacking'],
    ['apilada?s?|apilado|apilar', 'stacking'],
    ['ensamblaje', 'packaging'],
    ['libro contable', 'ledger'],
    ['contexto', 'context'],
    ['rendimiento', 'yield'],
    ['obleas?', 'wafer'],
    ['fábricas? de chips', 'fab'],
    ['chips?', 'chip'],
    ['GB300|B300|B200|Blackwell', 'gb300'],
    ['MI355X', 'mi355x'],
    ['HBM', 'hbm']
  ];

  var UI_EN = { history: 'See history', criteria: 'See criteria', hide: 'Hide',
    glossary: 'Glossary', examples: 'Examples', related: 'Related', close: 'Close' };
  var UI_ES = { history: 'Ver historial', criteria: 'Ver criterios', hide: 'Ocultar',
    glossary: 'Glosario', examples: 'Ejemplos', related: 'Relacionados', close: 'Cerrar' };

  // Frontera de palabra por idioma: \b es ASCII y falla con acentos («índice»),
  // así que el ES usa lookarounds Unicode (soporte 2023+, el mismo suelo del sitio).
  function buildRe(terms, uni) {
    var alt = terms.map(function (t) { return t[0]; }).join('|');
    return uni
      ? new RegExp('(?<![\\p{L}\\p{N}])(' + alt + ')(?![\\p{L}\\p{N}])', 'u')
      : new RegExp('\\b(' + alt + ')\\b');
  }
  function termIdIn(terms, txt) {
    for (var i = 0; i < terms.length; i++) {
      if (new RegExp('^(' + terms[i][0] + ')$', 'u').test(txt)) return terms[i][1];
    }
    return null;
  }



  // ── initArticle: TODO el runtime por raíz, un bundle L por idioma (17-sep) ──
  function initArticle(root, L) {
  var detail = root.querySelector('.av-detail');

  function avShow(k) {
    var d = L.DET[k];
    if (!d || !detail) return;
    var href = AV_ROUTES[k] || ('#' + L.LOCAL[k]);
    detail.innerHTML =
      '<p class="av-dk">' + d.k + '</p><h5>' + d.n + '</h5><p>' + d.p + '</p>' +
      '<div class="av-dstats">' + d.s.map(function (s) {
        var w = /no data|Derived|Overlaps|sin dato|Derivada|Solapa/.test(s) ? ' av-w' : '';
        return '<span class="av-dstat' + w + '">' + s + '</span>';
      }).join('') + '</div>' +
      '<p style="margin-top:14px"><a class="av-dgo" href="' + href + '">' + d.go + ' &rarr;</a></p>';
    // Los href de route (#/map/<slug>) NO se interceptan: esa navegación es del router
    // y debe cambiar el hash. Los locales (#av-*) los captura el delegado de abajo.
    root.querySelectorAll('g.av-node').forEach(function (g) {
      g.classList.toggle('av-on', g.getAttribute('data-k') === k);
    });
    wrapTerms(detail); // el panel también lleva términos de glosario (p. ej. «context»)
  }

  root.querySelectorAll('g.av-node').forEach(function (g) {
    var k = g.getAttribute('data-k');
    g.addEventListener('click', function () { avShow(k); });
    g.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); avShow(k); }
    });
  });
  avShow('cowos');

  // ── ÍNDICE GENERADO DEL DOM (17-sep, dictamen operador) ───────────────────
  // Los h3 con id del artículo son la ÚNICA fuente del índice — cero listas a
  // mano: el desajuste índice-títulos pasa de improbable a imposible, y si un
  // título cambia, el índice cambia solo. Texto VERBATIM (si no cabe, se adapta
  // el raíl, nunca el título). UN solo nivel: h3 — es el registro de título real
  // de todas las secciones; los h2 son kickers, y solo los h2.av-part entran,
  // como separadores de grupo sin enlace. Los contenedores llegan con hidden en
  // el markup: sin JS no se pinta chrome vacío. Este bloque es el «porqué» del
  // cambio a article-live.js que la nota de reestructura pedía declarar: la
  // generación en runtime la dictó el operador (17-sep), y el raíl navega por el
  // interceptor delegado de abajo sin una línea más.
  (function buildToc() {
    var ol = document.createElement('ol');
    ol.className = 'av-toc';
    var group = null;
    root.querySelectorAll('h2.av-part, h3[id]').forEach(function (el) {
      if (el.tagName === 'H2') { group = el.textContent; return; }
      if (group !== null) {
        var lp = document.createElement('li');
        lp.className = 'av-tocp';
        lp.textContent = group;
        ol.appendChild(lp);
        group = null;
      }
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = '#' + el.id;
      a.textContent = el.textContent;
      li.appendChild(a);
      ol.appendChild(li);
    });
    if (!ol.querySelector('a')) return; // sin títulos no hay índice — y no se despinta el hidden
    var rail = root.querySelector('.av-tocrail');
    var tocm = root.querySelector('.av-tocm');
    if (rail) { rail.querySelector('nav').appendChild(ol); rail.hidden = false; }
    if (tocm) { tocm.appendChild(ol.cloneNode(true)); tocm.hidden = false; }
  })();

  // «See history» / «See criteria»
  root.querySelectorAll('.av-vbtn').forEach(function (b) {
    b.addEventListener('click', function () {
      var h = root.querySelector('[data-h="' + b.getAttribute('data-t') + '"]');
      if (!h) return;
      var open = !h.hidden;
      h.hidden = open;
      b.textContent = open ? (b.getAttribute('data-t') === 'prediccion' ? L.UI.criteria : L.UI.history) : L.UI.hide;
    });
  });

  // Interceptor delegado: TODA ancla interna del artículo (href="#av-...") hace scroll
  // por JS sin escribir el hash. Cubre a.cite, el enlace a #av-receta del texto, y los
  // .av-dgo locales del panel — y cualquier ancla av- futura, sin lista que mantener.
  root.addEventListener('click', function (e) {
    var a = e.target.closest ? e.target.closest('a[href^="#av-"]') : null;
    if (!a || !root.contains(a)) return;
    var id = a.getAttribute('href').slice(1);
    var el = document.getElementById(id);
    if (!el) return;
    e.preventDefault();
    if (el.tagName === 'DETAILS') el.open = true;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (el.tagName === 'DETAILS') {
      var sm = el.querySelector('summary');
      if (sm) sm.focus({ preventScroll: true });
    }
    // resaltado de referencia pulsada (sustituye a :target, que exige hash)
    if (el.parentElement && el.parentElement.classList.contains('av-refs')) {
      root.querySelectorAll('.av-refs li.av-hit').forEach(function (li) { li.classList.remove('av-hit'); });
      el.classList.add('av-hit');
    }
  });

  // Envuelve términos en nodos de texto. Exclusiones: SVG (los nodos ya son botones),
  // enlaces y botones (nada anidado), títulos (subrayado feo), fuentes (se citan tal
  // cual), stats del panel y la meta del header.
  // summary excluido: un término dentro del <summary> abriría el drawer Y togglearía
  // el acordeón en el mismo clic — los términos reaparecen en el cuerpo de cada uno
  var AV_SKIP = 'svg,a,button,summary,h1,h2,h3,h4,h5,.av-refs,.av-dstats,.av-meta,.av-dk,.av-vtag,.av-vdate,.av-eyebrow';
  function wrapTerms(scope) {
    // el avShow('cowos') inicial corre antes de que AV_TERM_RE esté asignada (var
    // hoisted = undefined); el wrapTerms(detail) explícito de abajo cubre ese panel
    if (!scope || !L.RE) return;
    var walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, {
      acceptNode: function (node) {
        if (!node.nodeValue || !L.RE.test(node.nodeValue)) return NodeFilter.FILTER_REJECT;
        if (node.parentElement && node.parentElement.closest(AV_SKIP)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    var nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(function (node) {
      var frag = document.createDocumentFragment();
      var rest = node.nodeValue, m;
      while ((m = rest.match(L.RE))) {
        frag.appendChild(document.createTextNode(rest.slice(0, m.index)));
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'av-gl';
        b.setAttribute('data-g', termIdIn(L.TERMS, m[0]) || '');
        b.textContent = m[0];
        frag.appendChild(b);
        rest = rest.slice(m.index + m[0].length);
      }
      frag.appendChild(document.createTextNode(rest));
      node.parentNode.replaceChild(frag, node);
    });
  }
  wrapTerms(root);
  wrapTerms(detail);

  // ── drawer ──
  var scrim = document.createElement('div');
  scrim.className = 'av-drawer-scrim';
  scrim.hidden = true;
  var drawer = document.createElement('aside');
  drawer.className = 'av-drawer';
  drawer.hidden = true;
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-modal', 'true');
  drawer.setAttribute('aria-label', L.UI.glossary);
  root.appendChild(scrim);
  root.appendChild(drawer);
  var lastFocus = null;

  function openGloss(id) {
    var g = L.GLOSS[id];
    if (!g) return;
    var rel = (g.rel || []).filter(function (r) { return L.GLOSS[r]; });
    // Ejemplos: g = navegación interna del glosario (chip); u = enlace externo SOLO a
    // dominio oficial raíz (no se inventan rutas profundas que puedan 404ear); sin
    // ninguno de los dos = texto plano.
    var exHtml = (g.ex && g.ex.length)
      ? '<div class="av-drawer-ex"><span>' + L.UI.examples + '</span>' + g.ex.map(function (x) {
          var name = x.g
            ? '<button type="button" class="av-gl-chip" data-g="' + x.g + '">' + x.n + '</button>'
            : (x.u
              ? '<a class="av-ex-link" href="' + x.u + '" target="_blank" rel="noopener noreferrer">' + x.n + ' ↗</a>'
              : '<b>' + x.n + '</b>');
          return '<p class="av-ex-item">' + name + ' — ' + x.d + '</p>';
        }).join('') + '</div>'
      : '';
    drawer.innerHTML =
      '<div class="av-drawer-head"><p class="av-dk">' + L.UI.glossary + '</p>' +
      '<button type="button" class="av-drawer-x" aria-label="' + L.UI.close + '">ESC ✕</button></div>' +
      '<h5>' + g.t + '</h5>' +
      '<div class="av-drawer-body">' + g.d + '</div>' +
      exHtml +
      (rel.length
        ? '<div class="av-drawer-rel"><span>' + L.UI.related + '</span>' + rel.map(function (r) {
            return '<button type="button" class="av-gl-chip" data-g="' + r + '">' + L.GLOSS[r].t + '</button>';
          }).join('') + '</div>'
        : '');
    scrim.hidden = false;
    drawer.hidden = false;
    drawer.scrollTop = 0;
    drawer.querySelector('.av-drawer-x').focus({ preventScroll: true });
  }
  function closeGloss() {
    scrim.hidden = true;
    drawer.hidden = true;
    if (lastFocus && document.contains(lastFocus)) lastFocus.focus({ preventScroll: true });
    lastFocus = null;
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target.closest('.av-gl, .av-gl-chip, .av-drawer-x') : null;
    if (!t || !root.contains(t)) return; // cada raíz atiende solo su propio glosario
    if (t.classList.contains('av-drawer-x')) { closeGloss(); return; }
    if (t.classList.contains('av-gl') && drawer.hidden) lastFocus = t;
    openGloss(t.getAttribute('data-g'));
  });
  scrim.addEventListener('click', closeGloss);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !drawer.hidden) closeGloss();
  });
  } // fin initArticle

  var EN = { DET: AV_DET, LOCAL: AV_LOCAL, GLOSS: AV_GLOSS, TERMS: AV_TERMS,
             UI: UI_EN, RE: buildRe(AV_TERMS, false) };
  initArticle(enRoot, EN);
  if (esRoot) {
    initArticle(esRoot, { DET: AV_DET_ES, LOCAL: AV_LOCAL_ES, GLOSS: AV_GLOSS_ES,
                          TERMS: AV_TERMS_ES, UI: UI_ES, RE: buildRe(AV_TERMS_ES, true) });
  }

  // Conmutador de idioma del artículo: lo llama setLang() de app.js (una línea allí).
  // Sin JS nunca se llega aquí y se sirve el EN — el camino sin JS no cambia.
  window.avSetLang = function (lang) {
    if (!esRoot) return;
    var es = (lang === 'es');
    esRoot.hidden = !es;
    enRoot.hidden = es;
  };
})();
