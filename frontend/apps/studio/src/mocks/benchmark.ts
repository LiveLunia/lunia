import { random, type Plan, type Trial } from '../domain/benchmark.ts'
export const datasets = ['角色长对话 · 12 个用例', '补话与纠正 · 8 个用例', '记忆回访 · 4 个用例']
export const turns = 8
const scenes = ['日常陪伴', '情绪变化', '记忆回访', '补充限制', '事实纠正']
const topics = [
  ['今天下雨了，你有带伞吗？', '我带了。你那把伞呢，可别又落在教室了。'],
  ['周末想去看海。', '那就早点出发。海边风大，外套你自己记着拿。'],
  ['咖啡好苦。', '是谁非说自己能喝黑咖啡的？牛奶在左边。'],
  ['我的实验终于跑完了。', '真的？那今晚总算能早点睡了吧。'],
  ['面试又没通过。', '那就歇一晚。今天先不想面试了，我陪你坐一会。'],
  ['我是不是太麻烦你了？', '有点。不过我今天刚好很闲。'],
  ['刚才是我语气太冲了。', '哼，知道就好。刚才那件事我们再慢慢说。'],
  ['好久没和大家一起吃饭了。', '那家小店还开着呢。要不要再约一次？'],
  ['你还记得我上次把伞放在哪儿吗？', '教室最后一排，靠窗的桌子旁边。'],
  ['我平时喝什么来着？', '燕麦拿铁，半糖。不许说我记性差。'],
  ['上次那只猫叫什么名字？', '小满啊，你还给它拍了十几张照片。'],
  ['我们约好了什么时候碰面？', '周六下午三点，老地方。你可别迟到。'],
  ['等等，我只剩半小时。', '那就只去附近那家，回来还来得及。'],
  ['对了，别放花生。', '记住了。我再帮你问问酱料里有没有。'],
  ['先别发出去。', '还没发。等你确认了再说。'],
  ['注意，我只能坐公交。', '那就坐门口那趟，走两步就到了。'],
  ['说错了，是周五。', '好，改成周五。几点还是照旧吗？'],
  ['不是左边，是右边。', '右边那扇门？看到了。'],
  ['纠正一下，我已经到家了。', '到了就好。快换掉湿衣服。'],
  ['不是我的猫，是楼下那只。', '哦，是楼下每天等你回来的那只啊。'],
]
const clamp = (x: number) => Math.min(100, Math.max(0, x))
const models = ['DeepSeek V3.2', 'Qwen3 32B', 'Gemini 2.5 Flash']
export const caseCount = (name: string) => [12, 8, 4][datasets.indexOf(name)]
export function simulate(plan: Plan): Trial[] {
  const rows: Trial[] = []
  const rand = random(plan.seed),
    noise = () => rand() + rand() + rand() - 1.5
  const count = caseCount(plan.dataset),
    offset = plan.dataset === datasets[0] ? 0 : plan.dataset === datasets[1] ? 12 : 8
  for (let rep = 1; rep <= plan.repeats; rep++)
    for (let c = 0; c < count; c++)
      for (let turn = 1; turn <= turns; turn++) {
        const caseId = c + offset,
          scene = scenes[Math.floor(caseId / 4)]
        const [input, reply] = topics[caseId]
        for (let g = 0; g < plan.groups.length; g++) {
          const group = (g + turn + rep) % plan.groups.length
          const scheme = plan.groups[group],
            m = models.indexOf(scheme.model),
            t = scheme.temperature
          const p = scheme.prompt.includes('3.1') ? -3 : scheme.prompt.includes('克制') ? -1 : 0
          const depth = scheme.parts?.filter((s) => s.active).reduce((a, s) => a + s.body.length / 60, 0) ?? 0
          const graph = scheme.graph.includes('慢理解') ? 2 : scheme.graph.includes('群聊') ? -5 : 0
          const base =
            [90, 82, 86][m] +
            p +
            graph +
            depth -
            1.3 * (caseId % 4) -
            Math.abs(t - 0.7) * 6 -
            (1 - scheme.topP) * 3
          const swing = noise() * 7
          const persona = clamp(base + swing + 3 * Math.sin(turn * 1.4 + m) - turn * [0.27, 0.85, 0.52][m])
          const natural = clamp(base + swing + noise() * 5 + [-2, 4, 1][m] + t * 3)
          const memory = clamp(base + noise() * 9 + [-1, 1, 4][m] - turn * 0.72)
          const emotion = clamp(base + noise() * 8 + [2, -1, -3][m] + graph)
          const quality = (persona + natural + memory + emotion) / 4
          const roll = rand()
          const status = roll < 0.011 ? '超时' : roll < 0.022 ? '失败' : roll < 0.036 ? '异常' : '成功'
          const error = {
            成功: '',
            超时: '超过 8 秒等待窗口',
            失败: 'Provider 限流，未生成回复',
            异常: '输出结构校验失败',
          }[status]
          const text =
            m === 0 ? reply : m === 1 ? '嗯……' + reply.split('。')[0] + '。' : reply.replace('。', '呀。')
          const output = status === '成功' ? text : status === '异常' ? '[无效的动作格式]' : ''
          const inputTokens = Math.round(580 + turn * 161 + caseId * 9 + 36 * noise() + depth * 60)
          const outputTokens = output ? Math.ceil(output.length * 1.28) + Math.floor(rand() * 25) : 0
          const cached = Math.floor((inputTokens * (0.54 + turn * 0.031 + noise() * 0.09)) / 32) * 32
          const rate = [49, 36, 65][m] + noise() * 12
          const ttft = Math.round([290, 440, 320][m] + turn * 16 + noise() * 160 + (graph === 2 ? 140 : 0))
          const latency = status === '超时' ? 8000 : Math.round(ttft + (1000 * outputTokens) / rate)
          const speed = outputTokens ? (1000 * outputTokens) / (latency - ttft) : 0
          const cost =
            ((inputTokens - cached) * [2, 1, 3][m] +
              cached * [0.4, 0.3, 0.7][m] +
              outputTokens * [7, 4, 10][m]) /
            1e6
          rows.push({
            id: 'R' + String(rows.length + 1).padStart(5, '0'),
            group,
            caseId,
            scene,
            turn,
            rep,
            status,
            input,
            output,
            error,
            inputTokens,
            outputTokens,
            cached,
            cost,
            persona,
            natural,
            memory,
            emotion,
            quality,
            latency,
            speed,
            ttft: output ? ttft : 0,
          })
        }
      }
  return rows
}
