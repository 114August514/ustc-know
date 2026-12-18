"""Public training and development language banks. No held-out imports."""
from .benchmark_materials import Bank, Pattern as P


TRAIN = Bank(
    names="鸣蝉 承露 采荷 梅林 澄波 荷风 远岫 琴台 丹枫 栖凤 云锦 岩松 冬青 海棠 晓晴 "
          "凌波 雅竹 落霞 疏影 青岚 碧溪 怀玉 迎春 枫桥 南浦 杏林 临风 金桂 香雪 望春",
    services=(
        "开放周 周末课堂 实践营 体验课 联合展演", "研习班 集训营 读书会 研讨会 志愿行动",
        "写作计划 奖励项目 读者俱乐部 见习项目 交流团", "研究资助 作品征集 课题评选 讲坛招募 海报征集",
        "赛事报名 访学申请 演出征集 报告选拔 项目申报", "补贴 资料补助 实习证明 工作坊名额 资助金",
        "公益课 合唱团 舞蹈队 竞赛队 主题讲座", "研修机会 展位 名额调剂 交通补贴 暑期实训",
    ),
    questions=("{q}", "想请教一下，{q}", "咨询一个问题，{q}", "请帮忙查一下，{q}", "请问，{q}"),
    titles=("{name}工作通知", "{name}办理说明", "{name}相关规定", "{name}文件", "{name}公告"),
    patterns={
        "negation": (
            P("{name}可以{action}吗？", "{name}{v}{action}。", "action", ("不得", "可以")),
            P("参加{name}能不能{action}？", "{name}的规定是{v}{action}。", "action", ("禁止", "允许")),
            P("{name}允许{action}吗？", "参加{name}，{v}{action}。", "action", ("不能", "并非不能")),
            P("在{name}能否{action}？", "{name}明确规定，{v}{action}。", "action", ("不允许", "允许")),
            P("{name}能{action}吗？", "{name}参与者{v}{action}。", "action", ("不可以", "不是不可以")),
            P("有关{name}，是否可以{action}？", "{name}：{v}{action}。", "action", ("一律不得", "准许")),
        ),
        "exception": (
            P("{name}遇到{cause}，{v}，可以在{days}天内{action}吗？",
              "{name}一般不允许{action}。|仅因{cause}且经{office}批准的，可在{days}天内{action}。",
              "exclusion action", ("未经{office}批准", "已经{office}批准")),
            P("因{cause}，{v}。参加{name}能在{days}天内{action}吗？",
              "{name}原则上禁止{action}。|唯一例外为因{cause}并获{office}批准，允许在{days}天内{action}。",
              "exclusion action", ("尚未获{office}批准", "已获{office}批准")),
            P("{name}中因{cause}而{v}的人，在{days}天内可否{action}？",
              "{name}不得{action}。|但因{cause}并经{office}批准者可在{days}天内{action}，其余不适用。",
              "exclusion action", ("没有得到{office}批准", "得到{office}批准")),
        ),
        "intersection": (
            P("{v}校区的{who}同时是{also}，能在{name}{action}吗？",
              "本规定仅适用于{site}校区的{name}。|兼任{also}的{who}{permit}{action}。",
              "topic audience", ("{other_site}", "{site}")),
            P("我在{v}校区，是{who}也是{also}，{name}可以{action}吗？",
              "{name}，限{site}校区。|同时是{who}和{also}者{permit}{action}。",
              "topic audience", ("{other_site}", "{site}")),
            P("身为{who}兼{also}，在{v}校区参加{name}可以{action}吗？",
              "{site}校区{name}专用办法。|满足{who}及{also}两项身份的申请人{permit}{action}。",
              "topic audience", ("{other_site}", "{site}")),
        ),
        "effective_period": (
            P("{v}年度{name}截止时间是什么时候？",
              "本规定仅适用于{year}年度{name}。|截止时间为{deadline}。", "time time", ("{next}", "{year}")),
            P("{v}年{name}哪天几点截止？",
              "{name}本办法有效期为{year}年1月1日至{year}年12月31日。|受理截至{deadline}。",
              "time time", ("{next}", "{year}")),
            P("请告知{name}{v}年度的截止时间。",
              "{name}在{year}年度的截止时间是{deadline}。|本通知仅当年有效。",
              "time time", ("{next}", "{year}")),
        ),
        "correction": (
            P("{name}的截止时间是什么？", "{name}截止时间为{old}。|{v}截止时间为{deadline}。",
              "time time", ("另一页载明", "现更正为以下时间，原时间作废。")),
            P("{name}何时截止？", "{name}受理截至{old}。|{v}受理截至{deadline}。",
              "time time", ("同一事项还写明", "更正通知，前一时间不再适用。")),
            P("想了解{name}哪天几点截止。",
              "{name}：截止时间是{old}。|{v}截止时间是{deadline}。",
              "time time", ("同一通知还列出", "原条款废止，现行")),
        ),
        "multi_filter": (
            P("{name}需要哪些材料，办理渠道是什么？", "申请{name}需要提交{papers}。", "action"),
            P("申领{name}交什么材料，通过什么渠道办理？", "{name}申请材料为{papers}。", "action"),
            P("{name}如何递交，所需材料有哪些？", "{name}：须交{papers}。", "action"),
        ),
        "homonym": (
            P("{name}的{detail}是什么？", "{alias}{v}的主题是生态保护和社会服务。", "topic", ("{other}", "{service}")),
            P("想知道{name}的{detail}。", "{alias}{v}发展简史，记述筹备和创办经过。", "topic", ("{other}", "{service}")),
            P("能否说明{name}的{detail}？", "{alias}{v}围绕科普传播与校园历史展开。", "topic", ("{other}", "{service}")),
        ),
        "incomplete": (
            P("{name}的材料要求和办理渠道是什么？", "{name}所需材料为{papers}。", "action"),
            P("申请{name}交什么材料，在哪里办理？", "申办{name}须备齐{papers}。", "action"),
            P("在哪里办理{name}，要准备哪些材料？", "{name}要求提交{papers}，两份材料缺一不可。", "action"),
        ),
    },
)


DEV = Bank(
    names="远望 明澈 月华 夏木 书泉",
    services=(
        "公开课 园艺节 联谊会 运动营 夜校", "课程评比 学术沙龙 译文赛 轮训班 编程周",
        "创业大赛 征文赛 宣讲日 支教团 训练队", "交流资助 课程评优 研修报名 作品评比 版画征集",
        "志愿招募 设计赛 科技节 论文评比 学术年会", "餐费补助 图书津贴 仪器补贴 学习基金 困难补助",
        "研修社 讲习班 奖金 研修团 分享会", "短期交流 公益名额 出行补助 仪器预约 研学资格",
    ),
    questions=("劳驾，{q}", "有件事没弄清，{q}", "麻烦核实下，{q}"),
    titles=("{name}情况说明", "{name}政策问答", "{name}通知汇编"),
    patterns={
        "negation": (
            P("{name}这边能否{action}？", "按{name}细则，{v}{action}。", "action", ("不得", "并非不能")),
            P("报名{name}后是否允许{action}？", "{name}参与人员{v}{action}。", "action", ("禁止", "允许")),
        ),
        "exception": (
            P("我因{cause}，{v}，参加{name}能在{days}天内{action}吗？",
              "{name}不接受{action}。|例外仅限因{cause}且经{office}批准者，可在{days}天内{action}。",
              "exclusion action", ("未获{office}批准", "获得{office}批准")),
            P("{name}碰上{cause}，{v}，在{days}天内{action}行吗？",
              "{name}通常不得{action}。|因{cause}并已由{office}批准时，方可在{days}天内{action}。",
              "exclusion action", ("还没有{office}的批准", "已有{office}的批准")),
        ),
        "intersection": (
            P("我是{v}校区的{who}兼{also}，在{name}能否{action}？",
              "{name}本页只对{site}校区有效。|{who}同时为{also}的，{permit}{action}。",
              "topic audience", ("{other_site}", "{site}")),
            P("{v}校区{name}，兼有{who}和{also}身份能{action}吗？",
              "{name}限于{site}校区。|兼具{who}和{also}身份者{permit}{action}。",
              "topic audience", ("{other_site}", "{site}")),
        ),
        "effective_period": (
            P("{name}{v}年度的截止时间能查到吗？", "{name}条款只在{year}年内有效。|截止时间为{deadline}。",
              "time time", ("{next}", "{year}")),
            P("{v}年的{name}受理到什么时间？", "{year}年度{name}受理到{deadline}为止，次年失效。",
              "time", ("{next}", "{year}")),
        ),
        "correction": (
            P("{name}到底几点截止？", "{name}原载截止时间为{old}。|{v}截止时间为{deadline}。",
              "time time", ("同页也写道，", "更正后以此为准，")),
            P("{name}受理截止到什么时候？", "{name}受理截止为{old}。|{v}受理截止为{deadline}。",
              "time time", ("同一事项的另一段称，", "原时间取消，")),
        ),
        "multi_filter": (
            P("办理{name}具体要哪些材料，在哪里办？", "要申领{name}，应当提交{papers}。", "action"),
            P("{name}材料清单和办理渠道能说一下吗？", "申办{name}请备好{papers}。", "action"),
        ),
        "homonym": (
            P("有{name}的{detail}吗？", "{alias}{v}介绍各地山水风俗。", "topic", ("{other}", "{service}")),
            P("关于{name}，{detail}是什么？", "{alias}{v}介绍了公益活动的历史。", "topic", ("{other}", "{service}")),
        ),
        "incomplete": (
            P("{name}在哪里办，材料有哪些？", "{name}申请需提供{papers}。", "action"),
            P("请告知{name}的办理渠道与必需材料。", "{name}：材料清单包括{papers}。", "action"),
        ),
    },
)
