import type { Block, Definition, Group, Port, Setting, Socket } from './graph.ts'
export const catalog: Record<string, Definition> = {}
const parse = (spec: string): Port[] =>
  spec
    ? spec.split(' ').map((s) => {
        const [name, type] = s.split('/')
        return { name, type: type as Socket }
      })
    : []
const select = (name: string, ...choices: string[]): Setting => ({ name, value: choices[0], choices })
const val = (name: string, value: string | number | boolean): Setting => ({ name, value })
const range = (name: string, value: number, max = 1, min = 0, step = 0.01): Setting => ({
  name,
  value,
  range: [min, max, step],
})
const adv = (setting: Setting): Setting => ({ ...setting, advanced: true })
const advText = (name: string, value: string): Setting => ({ name, value, multiline: true, advanced: true })
let group: Group = '事件输入'
function def(
  kind: string,
  title: string,
  alias: string,
  desc: string,
  inputs: string,
  outputs: string,
  ...params: Setting[]
) {
  catalog[kind] = { kind, title, group, alias, desc, inputs: parse(inputs), outputs: parse(outputs), params }
}
const provider = () => select('模型', 'DeepSeek V3.2', 'Qwen3 32B', 'Gemini 2.5 Flash')
const eventKind = () => select('订阅', 'chat.message', 'chat.poke', 'chat.recall', 'actor.idle', 'custom')
const temp = () => range('温度', 0.75, 2)
const depth = () => select('深度', 'd0', 'd1', 'd2', 'system')
def(
  'ChatEvent',
  '消息事件',
  'event input 聊天 xiaoxi',
  '订阅标准事件，保留 EventEnvelope 原始引用',
  '',
  '事件/event 消息/text 用户/user',
  eventKind(),
  select('会话', '私聊', '群聊', '全部'),
  val('忽略自身', true),
  adv(val('去重窗口 (ms)', 400)),
)
def('Trigger', '手动触发', 'manual', '按需派发一次运行', '', '触发/flow')
def('Timer', '定时触发', 'schedule', '按周期创建内部事件', '', '事件/event', val('间隔 (s)', 60))
def(
  'Input',
  '自定义输入',
  'graph input',
  '定义调用方提供的输入字段',
  '',
  '值/any',
  val('字段', 'query'),
  select('类型', 'Text', 'Number', 'Event', 'JSON'),
)
def(
  'Dataset',
  '数据集',
  'dataset input',
  '逐条注入隔离的测试事件',
  '',
  '样本/event',
  select('来源', '人格稳定性', '补话处理'),
)
def(
  'Capability',
  '能力意图',
  'capability input',
  '来自文本模型的自然语言意图',
  '',
  '意图/intent',
  val('请求', '找一个装作无辜的表情'),
)
group = '过滤与仲裁'
def(
  'Filter',
  '事件过滤',
  'event filter guolv',
  '筛选事件类型与会话',
  '事件/event',
  '通过/event 拒绝/event',
  eventKind(),
  select('范围', '全部', '群聊', '私聊'),
)
def(
  'Regex',
  '正则匹配',
  'match 正则表达式',
  '匹配消息并提取命令',
  '事件/event',
  '匹配/event 未命中/event 命令/text',
  val('模式', '^/status'),
  val('忽略大小写', true),
)
def(
  'Policy',
  '事件仲裁',
  'consume priority policy',
  '申请消费权，控制默认 Actor 响应',
  '事件/event',
  '获准/event 让行/event',
  val('优先级', 100),
  select('策略', '独占', '并行', '旁听'),
)
def(
  'Permission',
  '权限校验',
  'guard',
  '按发送者检查权限',
  '事件/event',
  '允许/event 拒绝/event',
  select('角色', '管理员', '成员', '所有人'),
)
def(
  'Resolve',
  '感知补全',
  'resolve envelope',
  '构造感知副本，保留原始事件',
  '事件/event',
  '感知/event 文本/text',
)
def('Dedup', '事件去重', 'idempotent', '抑制回流与重复动作', '事件/event', '事件/event', val('TTL (s)', 60))
group = '调度控制'
def('Branch', '条件分支', 'if else branch', '按布尔值选择分支', '条件/bool 数据/any', '是/any 否/any')
def('Parallel', '并行派发', 'fork parallel', '让快慢路径读取同一快照', '事件/event', '快速/event 深入/event')
def(
  'Join',
  '聚合等待',
  'merge join',
  '同步多路分支或在超时后返回',
  'A/any B/any',
  '结果/any',
  select('等待', '全部', '最先完成'),
  val('超时 (ms)', 1500),
)
def(
  'Debounce',
  '补话合并',
  'debounce',
  '合并窗口内同一会话的补充消息',
  '事件/event',
  '合并/event',
  val('窗口 (ms)', 350),
)
def(
  'Schedule',
  '运行调度',
  'scheduler queue',
  '控制并发、排队与旧任务失效',
  '事件/event',
  '派发/event',
  select('冲突', '抢占旧任务', '串行', '并行'),
  val('并发', 2),
)
def(
  'Retry',
  '失败重试',
  'retry',
  '按退避策略调度失败任务',
  '失败/result',
  '重试/flow 放弃/result',
  val('上限', 2),
  val('退避 (ms)', 250),
)
group = '角色主体'
def(
  'Actor',
  '角色状态',
  'actor identity presence activity',
  '读取角色身份及唯一主要活动',
  '',
  '角色/actor 焦点/focus',
  select('角色', '小鸽子', '弥生'),
  select('活动', '对话中', '空闲', '游戏中'),
)
def(
  'Personality',
  '人格设定',
  'personality persona',
  '读取稳定人格基线和表达偏好',
  '角色/actor',
  '设定/prompt',
  select('版本', '小鸽子 v3.2', '小鸽子 v3.1', '克制表达 v2.0'),
)
def(
  'Focus',
  '注意力焦点',
  'focus attention',
  '评估焦点的转移、扩散与收回',
  '事件/event 当前/focus',
  '焦点/focus 权重/number',
  select('行为', '转移', '扩散', '收回'),
  range('阈值', 0.48),
)
def(
  'Concerns',
  '挂念事项',
  'concerns 关注 承诺',
  '按关注对象激活未竟承诺',
  '焦点/focus',
  '挂念/concern',
  select('期限', '近期', '长期'),
  val('事项', '提醒对方带伞'),
)
def(
  'Commitment',
  '更新挂念',
  'concern update',
  '请求登记或解除跟进事项',
  '事项/concern',
  '回执/result',
  select('操作', '登记', '完成', '延后'),
)
def(
  'Behavior',
  '行为请求',
  'behavior request actor',
  '把候选行为交给 Actor，允许沉默',
  '提议/behavior',
  '采用/behavior 放弃/bool',
  val('允许沉默', true),
)
group = '情感与认知'
def(
  'Emotion',
  '情绪评价',
  'emotion update appraisal qinggan',
  '根据消息评估情绪变化与表达强度',
  '消息/text',
  '强度/number 情绪/emotion 原文/text',
  select('评价', 'VAD', '离散情绪'),
  range('敏感度', 0.68),
  range('衰减', 0.24),
  adv(val('平滑窗口', 3)),
)
def(
  'Fast',
  '快反应',
  'fast reaction',
  '在短延迟预算内给出直觉反应',
  '事件/event',
  '直觉/emotion',
  val('时限 (ms)', 180),
  range('唤醒度', 0.6),
)
def(
  'Slow',
  '慢理解',
  'slow understanding',
  '结合背景与挂念修正初判',
  '事件/event 挂念/concern 记忆/memory',
  '理解/intent',
  provider(),
  val('时限 (ms)', 2400),
)
def(
  'Reconcile',
  '反应复核',
  'revision reconcile',
  '在提交前对齐直觉和深入理解',
  '直觉/emotion 理解/intent',
  '策略/intent',
  select('迟到', '下轮采用', '作废', '纠正'),
)
def(
  'Relation',
  '关系读取',
  'relation',
  '按人物读取关系与亲近程度',
  '对象/user',
  '亲密度/number',
  range('初始值', 0.42),
)
def(
  'EmotionState',
  '情感状态',
  'emotion read',
  '读取持续情绪与唤醒水平',
  '角色/actor',
  '感受/emotion 强度/number',
)
group = '记忆与经历'
def(
  'Memory',
  '记忆检索',
  'memory read retrieve jiyi',
  '按人物和语义召回派生记忆',
  '对象/user 角色/actor',
  '记忆/memory',
  select('范围', '共同经历', '长期记忆', '近期记忆'),
  val('Top K', 4),
  range('相关度', 0.72),
  adv(range('时间衰减', 0.15)),
)
def(
  'History',
  '经历查询',
  'history',
  '查询实际感知和已交付的行动',
  '角色/actor',
  '经历/memory',
  val('天数', 7),
)
def(
  'Associate',
  '联想扩散',
  'activation',
  '以有限预算扩散线索',
  '线索/memory 挂念/concern',
  '关联/memory',
  val('步数', 3),
  range('衰减', 0.55),
)
def(
  'Remember',
  '记忆提炼',
  'memory write',
  '从实际经历生成可修订的认知',
  '经历/memory',
  '提案/memory',
  range('可信度', 0.82),
)
def(
  'Record',
  '回执入史',
  'history record',
  '仅凭实际交付证据记录行为',
  '回执/result',
  '经历/memory',
  val('仅成功', true),
)
group = '数据处理'
def(
  'Curve',
  '曲线映射',
  'curve mapping 曲线',
  '把情绪强度映射成表达权重',
  '输入/number',
  '权重/number',
  select('曲线', '缓入缓出', '线性', '快速上升'),
  range('增益', 0.82),
)
def('Text', '文本常量', 'string constant', '可复用的字符串', '', '文本/text', val('内容', '今天也辛苦了'))
def(
  'Blur',
  '文本模糊',
  'blur mask 掩码',
  '对关键词或随机片段做掩码',
  '原文/text',
  '文本/text',
  range('强度', 0.35),
  val('掩码', '…'),
)
def(
  'Replace',
  '文本替换',
  'replace regex',
  '匹配并替换文本',
  '原文/text',
  '文本/text',
  val('匹配', '你好'),
  val('替换', '早呀'),
)
def('Concat', '文本拼接', 'concat', '组合两段文本', 'A/text B/text', '文本/text', val('分隔符', ' '))
def(
  'Compare',
  '数值比较',
  'compare',
  '比较数值与阈值',
  '数值/number',
  '条件/bool',
  select('运算', '大于', '小于', '等于'),
  val('阈值', 0.5),
)
def('Reroute', '中继', 'reroute', '为连线增加控制点', '入/any', '出/any')
group = '上下文'
def(
  'Prompt',
  '提示词注入',
  'prompt injection tishici',
  '将语气策略投影到指定深度',
  '情绪/emotion 消息/text',
  '指令/prompt 原文/text',
  select('模板', '傲娇语气', '克制关心', '日常闲聊'),
  depth(),
  advText('补充片段', ''),
  adv(val('优先级', 50)),
)
def(
  'Context',
  '上下文组装',
  'context builder harness 上下文',
  '整轮保留历史，按上下文预算组装',
  '强度/number 指令/prompt 消息/text 记忆/memory 人格/prompt',
  '上下文/context 用量/number',
  val('历史轮数', 8),
  select('预算', '8,192', '16,384', '32,768'),
  adv(val('保留前缀缓存', true)),
  adv(select('超限策略', '最旧整轮', '摘要压缩')),
)
def(
  'Session',
  '会话窗口',
  'session read',
  '按会话读取完整 Turn',
  '事件/event',
  '消息/context',
  val('轮数', 12),
)
def(
  'Continue',
  '结果回填',
  'harness continue',
  '将工具结果与原调用配对，继续生成',
  '结果/result',
  '上下文/context',
  val('关联请求', true),
)
def(
  'Trim',
  '上下文裁剪',
  'truncate budget',
  '保留系统前缀与工具调用配对',
  '上下文/context',
  '上下文/context',
  val('上限', 4096),
)
group = '模型协作'
def(
  'LLM',
  '文本生成',
  'provider llm run text model 模型调用',
  '通过 Provider 生成候选表达',
  '上下文/context 模型/model',
  '回复/text 意图/intent 用量/number',
  provider(),
  temp(),
  val('最大输出', 512),
  adv(range('Top P', 0.92)),
  adv(range('重复惩罚', 0.1, 2, 0, 0.05)),
  advText('补充系统指令', ''),
)
def(
  'Provider',
  '模型配置',
  'model config provider',
  '解析 Provider 别名与采样设置',
  '',
  '模型/model',
  provider(),
  temp(),
  val('流式输出', true),
)
def(
  'Decision',
  '决策模型',
  'decision model',
  '评估候选，选择行为或放弃',
  '策略/intent 候选/any',
  '行为/behavior 置信度/number',
  provider(),
  range('门槛', 0.62),
)
def(
  'ToolLLM',
  '工具模型',
  'tool llm classify',
  '统一理解意图并提取参数',
  '意图/intent',
  '请求/intent',
  provider(),
  range('置信度', 0.78),
)
def(
  'Embedding',
  '语义编码',
  'embedding',
  '生成检索线索',
  '文本/text',
  '向量/any',
  select('模型', 'bge-m3', 'text-embedding'),
)
group = '工具与资源'
def(
  'Router',
  '能力路由',
  'capability router',
  '一次识别，按能力标识分发',
  '请求/intent',
  '匹配/intent 未匹配/intent',
  val('能力', 'sticker.select'),
)
def(
  'Entry',
  '能力入口',
  'capability entry',
  '注册结构化参数，提取检索词',
  '能力/intent',
  '查询/text',
  val('标识', 'sticker.select'),
  val('字段', 'query'),
)
def(
  'Query',
  '资源集合',
  'resource query',
  '先限定逻辑集合，再按语义筛选',
  '查询/text',
  '集合/resource',
  select('集合', 'Stickers', 'Illustrations', 'Audio'),
)
def(
  'Search',
  '语义检索',
  'semantic search',
  '在指定集合内生成相似候选',
  '集合/resource',
  '候选/resource',
  range('相似度', 0.65),
  val('Top K', 10),
)
def(
  'Sticker',
  '表情包管理器',
  'sticker manager meme',
  'Tab 展开检索、选择与结果封装',
  '查询/text',
  '结果/result',
  select('集合', 'Stickers', 'Illustrations'),
  range('阈值', 0.65),
  val('近期去重', true),
)
def(
  'Execute',
  '工具调用',
  'tool executor',
  '按授权范围执行能力，返回调用回执',
  '请求/intent',
  '结果/result',
  val('超时 (s)', 5),
)
group = '行动输出'
def(
  'SendMessage',
  '发送消息',
  'action output send message 回复',
  '经 Actor 授权提交，由 ActionRouter 处理',
  '正文/text',
  '回执/result',
  select('目标', '当前会话', '仅预览'),
  val('空白跳过', true),
)
def(
  'Action',
  '行动提交',
  'action router',
  '提交已采用的行为',
  '行为/behavior',
  '回执/result',
  select('策略', '等待回执', '异步回流'),
)
def(
  'Output',
  '子图输出',
  'graph output',
  '返回引用和描述，尚未送达',
  '值/any',
  '结果/result',
  val('描述', '心虚地移开视线'),
)
def(
  'Emit',
  '发布事件',
  'event emit',
  '向事件总线派发自定义事件',
  '内容/any',
  '事件/event',
  val('类型', 'custom.done'),
)
def(
  'Status',
  '状态查询',
  'status probe',
  '查询实例状态，生成独立命令响应',
  '命令/event',
  '摘要/text',
  select('范围', '运行时', '队列', '资源'),
)
group = '实验评估'
def(
  'Judge',
  '人格评分',
  'llm judge',
  '按统一评价表评估角色行为',
  '回复/text',
  '评分/number',
  select('维度', '人格一致性', '自然度', '事实保持'),
)
def('Blind', '匿名比较', 'blind compare', '隐藏方案来源并随机排序', 'A/text B/text', '选择/result')
def(
  'Metric',
  '指标记录',
  'metrics',
  '在当前样本下记录指标',
  '数值/number',
  '记录/result',
  val('名称', 'consistency'),
)
def('Preview', '输出预览', 'debug log', '固定观察中间数据', '输入/any', '输出/any')
def('Subgraph', '子图', 'group', 'Tab 进入子图编辑', '', '')

export function ports(data: Block, side: 'inputs' | 'outputs') {
  return data[side] ?? catalog[data.kind][side]
}
export function defaultPinnedParams(def: Definition): string[] {
  return def.params.filter((p) => !p.advanced).map((p) => p.name)
}
export function readParamValue(data: Block, setting: Setting): string | number | boolean {
  return data.params[setting.name] !== undefined ? data.params[setting.name] : setting.value
}
export function searchNodes(query: string, defs = Object.values(catalog)) {
  const words = query.toLowerCase().trim().split(/\s+/)
  return defs
    .filter((d) =>
      words.every((w) =>
        [d.title, d.group, d.kind, d.alias, d.desc].some((t) => {
          let i = 0
          for (const c of t.toLowerCase()) if (c === w[i]) i++
          return i === w.length
        }),
      ),
    )
    .sort((a, b) => Number(b.title.includes(query)) - Number(a.title.includes(query)))
}
