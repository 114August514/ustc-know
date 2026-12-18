export interface CampusSystemLink {
  name: string;
  detail: string;
  url: string;
  keywords?: string[];
}

export interface CampusSystemGroup {
  id: string;
  label: string;
  links: CampusSystemLink[];
}

/**
 * Static shortcuts to campus systems. These are outbound links only:
 * the app does not sign in or collect data from them.
 */
export const CAMPUS_SYSTEM_GROUPS: CampusSystemGroup[] = [
  {
    id: "study",
    label: "教务与学习",
    links: [
      { name: "综合教务", detail: "选课与成绩", url: "https://jw.ustc.edu.cn", keywords: ["教务", "选课", "查成绩", "课表", "jw"] },
      { name: "本科培养方案", detail: "课程目录", url: "https://catalog.ustc.edu.cn", keywords: ["培养方案", "课程目录", "catalog"] },
      { name: "Blackboard", detail: "课程平台", url: "https://bb.ustc.edu.cn", keywords: ["bb", "黑板", "网课", "作业"] },
      { name: "研究生信息平台", detail: "培养与学籍", url: "https://yjs1.ustc.edu.cn", keywords: ["研究生", "yjs", "学籍"] },
      { name: "本科科研实践", detail: "大研计划", url: "https://rstar.ustc.edu.cn", keywords: ["大研", "rstar", "大学生研究计划"] },
    ],
  },
  {
    id: "research",
    label: "实践与科研工具",
    links: [
      { name: "创新实践基地", detail: "3D 打印预约", url: "https://booking.ipb.ustc.edu.cn", keywords: ["3d打印", "3d", "创新基地", "ipb"] },
      { name: "工程实践中心", detail: "设备预约", url: "https://booking.epc-ietc.ustc.edu.cn", keywords: ["金工", "工程实践", "epc"] },
      { name: "虚拟实验平台", detail: "Vlab", url: "https://vlab.ustc.edu.cn", keywords: ["vlab", "虚拟机", "虚拟实验"] },
      { name: "开源镜像站", detail: "软件源", url: "https://mirrors.ustc.edu.cn", keywords: ["镜像", "mirrors", "软件源"] },
      { name: "LUG 文档", detail: "Linux 用户协会", url: "https://lug.ustc.edu.cn/wiki/", keywords: ["lug", "linux", "wiki"] },
      { name: "超算中心", detail: "计算资源", url: "https://scc.ustc.edu.cn", keywords: ["超算", "scc", "集群"] },
    ],
  },
  {
    id: "life",
    label: "门户、学工与生活",
    links: [
      { name: "智慧门户", detail: "统一入口", url: "https://i.ustc.edu.cn", keywords: ["门户", "信息门户", "一网通办"] },
      { name: "学工一体化", detail: "事务办理", url: "https://xgyth.ustc.edu.cn", keywords: ["学工", "xgyth", "请假", "资助"] },
      { name: "双创基金", detail: "项目预约", url: "https://cxcy.ustc.edu.cn", keywords: ["双创", "大创", "cxcy"] },
      { name: "科大邮箱", detail: "邮件", url: "https://email.ustc.edu.cn", keywords: ["邮箱", "邮件", "mail", "email"] },
      { name: "科大网盘", detail: "云存储", url: "https://pan.ustc.edu.cn", keywords: ["网盘", "云盘", "pan"] },
      { name: "图书馆", detail: "馆藏与座位", url: "https://lib.ustc.edu.cn", keywords: ["图书", "借书", "座位", "lib"] },
      { name: "就业信息网", detail: "招聘与实习", url: "https://job.ustc.edu.cn", keywords: ["就业", "招聘", "实习", "job"] },
      { name: "青春科大", detail: "校团委", url: "https://young.ustc.edu.cn", keywords: ["团委", "青春科大", "young"] },
      { name: "校医院", detail: "就诊服务", url: "https://hospital.ustc.edu.cn", keywords: ["医院", "挂号", "体检", "hospital"] },
      { name: "心理健康中心", detail: "咨询预约", url: "https://smile.ustc.edu.cn", keywords: ["心理", "咨询", "smile"] },
    ],
  },
];

/** Match direct campus system shortcuts for a search query (Google OneBox style). */
export function matchCampusSystems(query: string, limit = 3): CampusSystemLink[] {
  const q = query.trim().toLowerCase();
  if (q.length < 2) return [];
  const scored: Array<{ link: CampusSystemLink; score: number }> = [];
  for (const group of CAMPUS_SYSTEM_GROUPS) {
    for (const link of group.links) {
      const name = link.name.toLowerCase();
      const detail = link.detail.toLowerCase();
      const kws = (link.keywords || []).map((k) => k.toLowerCase());
      let score = 0;
      if (name === q || kws.includes(q)) score = 100;
      else if (name.includes(q) || q.includes(name)) score = 80;
      else if (kws.some((k) => k.length >= 2 && (k.includes(q) || q.includes(k)))) score = 60;
      else if (detail.includes(q)) score = 40;
      if (score > 0) scored.push({ link, score });
    }
  }
  scored.sort((a, b) => b.score - a.score);
  const seen = new Set<string>();
  const out: CampusSystemLink[] = [];
  for (const item of scored) {
    if (seen.has(item.link.url)) continue;
    seen.add(item.link.url);
    out.push(item.link);
    if (out.length >= limit) break;
  }
  return out;
}
