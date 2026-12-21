import type { PluginItem } from '@/types/plugin'

export const INITIAL_PLUGINS: PluginItem[] = [
  {
    id: 'wf.group-command-router',
    name: '群聊命令路由',
    kind: 'workflow',
    version: '1.2.0',
    author: 'Lunia Studio',
    summary: '拦截以 /status 开头的群聊状态指令并返回运行摘要，高优先级独占派发。',
    enabled: true,
    state: 'active',
    sourcePath: 'graphs/group-command-router.lunia.json',
    studioGraphId: 2,
    studioGraphName: '群聊命令路由',
    subscribedEvents: ['chat.message'],
    priority: 100,
    routingPolicy: '独占',
    capabilities: ['regex.match', 'action.send_message'],
    dependencies: [
      { name: 'lunia.studio.runtime', requirement: '>=0.1.0', satisfied: true },
      { name: 'napcat.adapter', requirement: '>=0.1.0', satisfied: true },
    ],
    updatedAt: '今天 17:40',
    callsToday: 19,
    avgLatencyMs: 42,
    configurable: true,
    configYaml: `pattern: "^/status"
policy: exclusive
priority: 100
allow_private: true
silent_on_miss: true`,
  },
  {
    id: 'wf.tsundere-tone-craft',
    name: '傲娇生成器',
    kind: 'workflow',
    version: '0.9.4',
    latestVersion: '1.0.0',
    author: 'Lunia Studio',
    summary: '结合情绪评价、曲线映射与动态提示词注入，按情境调整回复语气与表达幅度。',
    enabled: true,
    state: 'active',
    sourcePath: 'graphs/tsundere-generator.lunia.json',
    studioGraphId: 0,
    studioGraphName: '傲娇生成器',
    subscribedEvents: ['chat.message'],
    priority: 60,
    routingPolicy: '独占',
    capabilities: ['emotion.vad', 'prompt.inject', 'llm.generate'],
    dependencies: [
      { name: 'lunia.studio.runtime', requirement: '>=0.1.0', satisfied: true },
      { name: 'llm.model:chat', requirement: 'bound', satisfied: true },
    ],
    updatedAt: '今天 16:12',
    callsToday: 34,
    avgLatencyMs: 862,
    configurable: true,
    configYaml: `emotion_model: vad
sensitivity: 0.68
decay: 0.24
inject_depth: d0
temperature: 0.75`,
  },
  {
    id: 'wf.sticker-selector',
    name: '表情包管理器',
    kind: 'workflow',
    version: '0.8.2',
    author: 'Lunia Studio',
    summary: '根据当前语义和情绪标签从逻辑资源集合中检索候选表情包并交给角色决策。',
    enabled: false,
    state: 'disabled',
    sourcePath: 'graphs/sticker-manager.lunia.json',
    studioGraphId: 1,
    studioGraphName: '表情包管理器',
    subscribedEvents: ['sticker.select'],
    priority: 40,
    routingPolicy: '并行',
    capabilities: ['resource.search', 'sticker.rank'],
    dependencies: [
      { name: 'lunia.studio.runtime', requirement: '>=0.1.0', satisfied: true },
      { name: 'resource.collection:stickers', requirement: 'indexed', satisfied: true },
    ],
    updatedAt: '昨天 20:05',
    callsToday: 0,
    avgLatencyMs: 128,
    configurable: true,
    configYaml: `collection: stickers_default
top_k: 4
min_similarity: 0.72
allow_fallback: false`,
  },
  {
    id: 'ext.napcat-media-bridge',
    name: 'NapCat 媒体按需感知',
    kind: 'code',
    version: '0.4.1',
    latestVersion: '0.4.3',
    author: 'Lunia Core',
    summary: '为 QQ 聊天图片与引用消息提供短索引登记、限时原图拉取和视觉续接回填。',
    enabled: true,
    state: 'active',
    sourcePath: 'extensions/napcat_media_bridge/plugin.py',
    subscribedEvents: ['chat.message', 'actor.perceive'],
    capabilities: ['resource.fetch', 'vision.perceive', 'quote.resolve'],
    dependencies: [
      { name: 'lunia-core', requirement: '>=0.1.0', satisfied: true },
      { name: 'httpx', requirement: '>=0.28', satisfied: true },
    ],
    updatedAt: '今天 14:22',
    callsToday: 27,
    avgLatencyMs: 185,
    configurable: true,
    configYaml: `max_image_mb: 10
cache_ttl_seconds: 1800
resolve_quoted_media: true
vision_alias: vision`,
  },
  {
    id: 'ext.poke-back-companion',
    name: '轻交互回戳响应',
    kind: 'code',
    version: '0.3.0',
    author: 'Tlipoca',
    summary: '监听群聊与私聊戳一戳事件，按冷却时间生成自然回戳与短句回应。',
    enabled: true,
    state: 'idle',
    sourcePath: 'extensions/poke_companion/plugin.py',
    subscribedEvents: ['chat.poke'],
    priority: 30,
    routingPolicy: '并行',
    capabilities: ['action.poke', 'actor.hint'],
    dependencies: [
      { name: 'lunia-core', requirement: '>=0.1.0', satisfied: true },
    ],
    updatedAt: '3 天前',
    callsToday: 5,
    avgLatencyMs: 64,
    configurable: true,
    configYaml: `cooldown_seconds: 45
reply_probability: 0.85
group_quiet_hours: "01:00-07:00"`,
  },
  {
    id: 'ext.local-memory-indexer',
    name: '本地经历索引桥接',
    kind: 'code',
    version: '0.2.0-beta',
    author: 'Lunia Labs',
    summary: '实验性向量检索桥接，用于连接本地嵌入服务并在上下文组装前召回历史经历。',
    enabled: true,
    state: 'warning',
    stateReason: '依赖项 local-vllm 密钥环境变量未配置，已自动降级为只读旁路。',
    sourcePath: 'extensions/memory_indexer/plugin.py',
    subscribedEvents: ['history.appended', 'context.assemble'],
    capabilities: ['memory.search', 'embedding.encode'],
    dependencies: [
      { name: 'lunia-core', requirement: '>=0.1.0', satisfied: true },
      { name: 'provider:local-vllm', requirement: 'api_key configured', satisfied: false },
    ],
    updatedAt: '5 天前',
    callsToday: 0,
    avgLatencyMs: 0,
    configurable: true,
    configYaml: `provider: local-vllm
top_k: 4
min_score: 0.68
degrade_on_offline: true`,
  },
]
