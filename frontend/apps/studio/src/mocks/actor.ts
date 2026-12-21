export const scenes = [
  {
    name: '失约后的解释',
    message: '今天不能过来了。',
    extra: '刚才在陪室友去医院，手机也快没电了。',
    memory: '昨晚约好一起去看海。',
    concern: '等他确认下午的行程',
    initial: '失落',
    later: '担心',
    draft: '说好的啊……',
    reply: '你先陪他。等有空了，记得跟我说一声。',
    thought: '原因是突发状况，失约并不代表对方轻视约定。',
    follow: '晚些时候问问室友的情况',
    vad: [0.32, 0.52, 0.37],
    revised: [0.45, 0.71, 0.55],
  },
  {
    name: '快回应与迟到补话',
    message: '我的外卖不见了！',
    extra: '找到了，在楼下另一个架子上。',
    memory: '门口有两个外卖架，位置常弄混。',
    concern: '晚饭还没吃',
    initial: '吃惊',
    later: '松了口气',
    draft: '欸？',
    reply: '吓我一跳。好啦，趁热吃。',
    thought: '新事实推翻了丢失判断，无需继续提供寻找建议。',
    follow: '',
    vad: [0.42, 0.84, 0.32],
    revised: [0.73, 0.37, 0.65],
  },
  {
    name: '撤回与静默',
    message: '有件事想让你帮忙……',
    extra: '对方撤回了消息',
    memory: '对方希望保留私人空间。',
    concern: '留意主动求助',
    initial: '好奇',
    later: '克制',
    draft: '怎么啦？',
    reply: '',
    thought: '撤回使待提交内容失效，保留感知，停止生成。',
    follow: '',
    vad: [0.64, 0.58, 0.6],
    revised: [0.51, 0.26, 0.49],
  },
]
export const assets = [
  {
    id: '128',
    name: '侧过脸装作不知道',
    tags: '无辜 装傻 心虚',
    collection: 'Stickers',
    recent: true,
    face: '¬ ‿ ¬',
    color: 'plum',
  },
  {
    id: '047',
    name: '睁大眼睛',
    tags: '惊讶 无辜 期待',
    collection: 'Stickers',
    recent: false,
    face: '⊙ ‿ ⊙',
    color: 'blue',
  },
  {
    id: '216',
    name: '心虚地移开视线',
    tags: '心虚 躲闪 无辜',
    collection: 'Stickers',
    recent: false,
    face: '◔ ︿ ◔',
    color: 'teal',
  },
  {
    id: '095',
    name: '委屈地低下头',
    tags: '委屈 伤心',
    collection: 'Stickers',
    recent: false,
    face: '˘ ︹ ˘',
    color: 'rose',
  },
  {
    id: '314',
    name: '一起庆祝',
    tags: '开心 期待 庆祝',
    collection: 'Stickers',
    recent: false,
    face: '≧ ▽ ≦',
    color: 'orange',
  },
  {
    id: '234',
    name: '小鸽子设定图',
    tags: '无辜 立绘',
    collection: 'Illustrations',
    recent: false,
    face: '◕ ◡ ◕',
    color: 'blue',
  },
]
export function rank(
  list: typeof assets,
  query: string,
  collection: string,
  recent: boolean,
  min: number,
  k: number,
) {
  return list
    .filter((a) => a.collection === collection && !(recent && a.recent))
    .map((a) => {
      const hits = a.tags.split(' ').filter((w) => w && query.includes(w)).length
      const score = Math.min(
        0.99,
        0.37 + (Number(a.id) % 19) * 0.01 + 0.32 * hits + (query.includes(a.name) ? 0.14 : 0),
      )
      return { ...a, score }
    })
    .filter((a) => a.score >= min)
    .sort((a, b) => b.score - a.score)
    .slice(0, k)
}
