import { useState } from "react"
import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Menu,
  MenuItem,
  Tab,
  Tabs,
  useMediaQuery,
} from "@mui/material"
import ExpandMore from "@mui/icons-material/ExpandMore"
import Tune from "@mui/icons-material/Tune"
import Close from "@mui/icons-material/Close"
import { departments, deptName, filtered, topics, type View } from "./state"
import { formatLabel, type Source } from "./api"
import type { Go } from "./ui"

type FiltersProps = { v: View; go: Go; sites: Source[] }
const formats = ["html", "pdf", "docx", "doc", "xlsx", "xls", "pptx", "ppt", "zip"]

function FilterForm({
  v,
  sites,
  go,
  date,
  close,
  find,
}: FiltersProps & {
  date: string
  close: () => void
  find: () => void
}) {
  const [draft, setDraft] = useState(v)
  const latest = Number(date.slice(0, 4))
  const years = Array.from({ length: 10 }, (_, i) => latest - i)
  if (draft.year && !years.includes(draft.year)) years.push(draft.year)
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        close()
        go(filtered(v, draft))
      }}
    >
      <DialogTitle id="filter-title">
        筛选
        <IconButton onClick={close} aria-label="关闭筛选">
          <Close />
        </IconButton>
      </DialogTitle>
      <DialogContent className="filter-fields">
        {v.topic && (
          <label>
            部门类型
            <select
              value={draft.dept || ""}
              onChange={(e) => setDraft({ ...draft, dept: e.target.value || undefined, source: undefined })}
            >
              {departments.map(([id, name]) => (
                <option value={id} key={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          信息来源
          <select
            value={draft.source || ""}
            onChange={(e) => setDraft({ ...draft, source: e.target.value || undefined, dept: undefined })}
          >
            <option value="">全部来源</option>
            {sites.map((s) => (
              <option key={s.source_id} value={s.source_id}>
                {s.source_name || s.source_id}
              </option>
            ))}
          </select>
        </label>
        <div className="paired">
          <label>
            文件格式
            <select
              value={draft.format || ""}
              onChange={(e) => setDraft({ ...draft, format: e.target.value || undefined })}
            >
              <option value="">全部格式</option>
              {formats.map((f) => (
                <option value={f} key={f}>
                  {formatLabel(f)}
                  {["pdf", "html", "zip"].includes(f) ? "" : " (." + f + ")"}
                </option>
              ))}
            </select>
          </label>
          <label>
            发布年份
            <select
              value={draft.year || ""}
              onChange={(e) => setDraft({ ...draft, year: Number(e.target.value) || undefined })}
            >
              <option value="">不限年份</option>
              {years.map((y) => (
                <option value={y} key={y}>
                  {y}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={!!draft.attachments}
            onChange={(e) => setDraft({ ...draft, attachments: e.target.checked })}
          />
          只看附件
        </label>
        {v.topic === "deadlines" && (
          <label className="check">
            <input
              type="checkbox"
              checked={!!draft.undated}
              onChange={(e) => setDraft({ ...draft, undated: e.target.checked })}
            />
            年份待核对
          </label>
        )}
      </DialogContent>
      <DialogActions>
        <Button
          onClick={() => {
            close()
            find()
          }}
        >
          查找站点
        </Button>
        <Button onClick={close}>取消</Button>
        <Button type="submit" variant="contained">
          应用筛选
        </Button>
      </DialogActions>
    </form>
  )
}

export function Filters({
  v,
  go,
  sites,
  find,
  date,
  expanded,
  setExpanded,
}: FiltersProps & {
  find: () => void
  date: string
  expanded: boolean
  setExpanded: (value: boolean) => void
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  const phone = useMediaQuery("(max-width: 559px)")
  const compact = useMediaQuery("(max-width: 719px)")
  const tiny = useMediaQuery("(max-width: 379px)")
  const choices = (v.topic ? topics : departments).map(([id, name]) => [id, name] as const)
  const active = v.topic || v.dept || ""
  const limit = tiny ? 2 : phone ? 3 : compact ? 5 : choices.length
  const priority = choices.filter(([id]) => id === active)
  const visible = choices.slice(0, limit)
  if (!visible.some(([id]) => id === active)) visible.splice(-1, 1, ...priority)
  const other = choices.filter(([id]) => !visible.some((row) => row[0] === id))
  function choose(id: string) {
    setAnchor(null)
    go(
      filtered(
        v,
        v.topic
          ? { topic: topics.find(([key]) => key === id)?.[0], sort: undefined, undated: undefined }
          : { dept: id || undefined, source: undefined },
      ),
    )
  }
  return (
    <div className="nav-line">
      <div className="dept-inner">
        <Tabs
          value={active}
          aria-label={v.topic ? "校园专题" : "按部门筛选"}
          variant="scrollable"
          scrollButtons={false}
          onChange={(_, id: string) => choose(id)}
        >
          {visible.map(([id, name]) => (
            <Tab key={id} label={name} value={id} />
          ))}
        </Tabs>
        {other.length > 0 && (
          <>
            <Button
              className="more-tabs"
              aria-haspopup="menu"
              aria-expanded={!!anchor}
              endIcon={<ExpandMore />}
              onClick={(e) => setAnchor(e.currentTarget)}
            >
              更多
            </Button>
            <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)}>
              {other.map(([id, name]) => (
                <MenuItem key={id} onClick={() => choose(id)}>
                  {name}
                </MenuItem>
              ))}
            </Menu>
          </>
        )}
        <Button
          className="filter-toggle"
          startIcon={<Tune />}
          aria-label="筛选工具"
          aria-haspopup="dialog"
          aria-expanded={expanded}
          onClick={() => setExpanded(true)}
        >
          筛选
        </Button>
      </div>
      <Dialog
        open={expanded}
        onClose={() => setExpanded(false)}
        className="filter-dialog"
        maxWidth="xs"
        fullWidth
        aria-labelledby="filter-title"
      >
        <FilterForm {...{ v, go, sites, find, date }} close={() => setExpanded(false)} />
      </Dialog>
    </div>
  )
}

export function Active({ v, go, sites }: FiltersProps) {
  const labels = {
    dept: v.topic && deptName(v.dept),
    source: sites.find((s) => s.source_id === v.source)?.source_name || v.source,
    format: v.format && formatLabel(v.format),
    year: v.year,
    attachments: v.attachments && "只看附件",
    undated: v.undated && "年份待核对",
  }
  const chips = Object.entries(labels).filter(([, value]) => value)
  if (!chips.length) return null
  return (
    <div className="active-conditions" aria-label="当前筛选">
      {chips.map(([key, label]) => (
        <button key={key} aria-label={"移除筛选 " + label} onClick={() => go(filtered(v, { [key]: undefined }))}>
          {label} <Close />
        </button>
      ))}
      {chips.length > 1 && <Button onClick={() => go({ topic: v.topic, q: v.q, sort: v.sort })}>清除筛选</Button>}
    </div>
  )
}
