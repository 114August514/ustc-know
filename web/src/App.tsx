import { useCallback, useEffect, useRef, useState } from "react";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { TooltipProvider } from "@/components/ui/tooltip";
import {
  getDocument,
  getFeed,
  getHealth,
  getSources,
  getStats,
  searchDocs,
  synthesizeDocs,
} from "./api";
import { ActionChips } from "./components/ActionChips";
import { CommandPalette, type PresetQuery } from "./components/CommandPalette";
import { DocInspector } from "./components/DocInspector";
import { FilterBar } from "./components/FilterBar";
import { Header } from "./components/Header";
import { ResultList } from "./components/ResultList";
import { SearchComposer } from "./components/SearchComposer";
import { SourcesDialog } from "./components/SourcesDialog";
import { SynthesisPanel } from "./components/SynthesisPanel";
import type {
  BackendMode,
  CorpusStats,
  DocumentItem,
  FeedResponse,
  FeedTopic,
  HealthStatus,
  SearchFilters,
  SearchResponse,
  SourceItem,
  SynthesisCitation,
  SynthesisResponse,
} from "./types";

const RECENT_STORAGE_KEY = "ustc-search:recent:v1";

const DEFAULT_FILTERS: SearchFilters = {
  site_id: "",
  dept_type: "",
  doc_type: "",
  doc_kind: "",
  year: "",
  opportunity_only: false,
  attachments_only: false,
  sort_by: "relevance",
  backend: "auto",
};

const PRESET_QUERIES: PresetQuery[] = [
  { q: "转专业 申请表", kind: "form", note: "转专业审批与申请模板" },
  { q: "大研计划 申请表", kind: "form", note: "本科生科研立项表" },
  { q: "奖学金 评选", kind: "", note: "评审通知与申请表" },
  { q: "软件学院 培养", kind: "curriculum", note: "各届专业培养方案" },
  { q: "计算机学院 下载", kind: "", note: "学院常用表格汇总" },
  { q: "超算 账号", kind: "guide", note: "账号申请与使用说明" },
  { q: "国际 交流 暑校", kind: "", note: "暑期学校与海外交流" },
  { q: "图书馆 电子资源", kind: "guide", note: "校外访问图书馆指南" },
];

interface DocHistoryEntry {
  docId: string;
  title: string;
  tab: "text" | "pdf" | "relations";
}

function loadRecentQueries(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0).slice(0, 5);
  } catch {
    return [];
  }
}

function saveRecentQueries(items: string[]) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // ignore storage errors
  }
}

export default function App() {
  const [queryInput, setQueryInput] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [filters, setFilters] = useState<SearchFilters>(DEFAULT_FILTERS);
  const [isDesktop, setIsDesktop] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1024 : true,
  );
  const [focusMode, setFocusMode] = useState(false);

  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [stats, setStats] = useState<CorpusStats | null>(null);
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const [recentQueries, setRecentQueries] = useState<string[]>(loadRecentQueries);

  const [searchData, setSearchData] = useState<SearchResponse | null>(null);
  const [activeTopic, setActiveTopic] = useState<FeedTopic | null>(null);
  const [feedData, setFeedData] = useState<FeedResponse | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [selectedDoc, setSelectedDoc] = useState<DocumentItem | null>(null);
  const [docLoading, setDocLoading] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<"text" | "pdf" | "relations">("text");
  const [docHistory, setDocHistory] = useState<DocHistoryEntry[]>([]);

  const [selectMode, setSelectMode] = useState(false);
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [synthData, setSynthData] = useState<SynthesisResponse | null>(null);
  const [synthLoading, setSynthLoading] = useState(false);
  const [synthError, setSynthError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<SynthesisCitation | null>(null);
  const [liveStatus, setLiveStatus] = useState("");

  const heroTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const dockInputRef = useRef<HTMLInputElement | null>(null);
  const slashGuardUntilRef = useRef<number>(0);
  const searchAbortRef = useRef<AbortController | null>(null);
  const docAbortRef = useRef<AbortController | null>(null);
  const synthAbortRef = useRef<AbortController | null>(null);

  const selectedDocRef = useRef<DocumentItem | null>(null);
  const inspectorTabRef = useRef<"text" | "pdf" | "relations">("text");
  selectedDocRef.current = selectedDoc;
  inspectorTabRef.current = inspectorTab;

  useEffect(() => {
    return () => {
      searchAbortRef.current?.abort();
      docAbortRef.current?.abort();
      synthAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (selectedDoc) {
      document.title = `${selectedDoc.title} · 中科大校内文库`;
    } else if (activeQuery) {
      document.title = `${activeQuery} · 搜索结果 · 中科大校内文库`;
    } else if (activeTopic) {
      document.title = `${feedData?.topic_label || "专题浏览"} · 中科大校内文库`;
    } else {
      document.title = "中科大校内文库";
    }
  }, [activeQuery, activeTopic, feedData?.topic_label, selectedDoc]);

  useEffect(() => {
    const mql = window.matchMedia("(min-width: 1024px)");
    const onChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
    setIsDesktop(mql.matches);
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);

  const refreshMetadata = useCallback(async (backendMode: BackendMode) => {
    try {
      const [h, st, src] = await Promise.all([
        getHealth(),
        getStats(backendMode),
        getSources(backendMode),
      ]);
      setHealth(h);
      setStats(st);
      setSources(src.sources);
    } catch {
      // ignore transient status errors
    }
  }, []);

  useEffect(() => {
    void refreshMetadata(filters.backend);
  }, [filters.backend, refreshMetadata]);

  const recordRecentQuery = useCallback((q: string) => {
    setRecentQueries((prev) => {
      const next = [q, ...prev.filter((item) => item !== q)].slice(0, 5);
      saveRecentQueries(next);
      return next;
    });
  }, []);

  const clearRecentQueries = useCallback(() => {
    setRecentQueries([]);
    saveRecentQueries([]);
  }, []);

  const executeFeed = useCallback(
    async (
      topic: FeedTopic,
      nextFilters: SearchFilters,
      synthesisMode: "extractive" | "llm" = "extractive",
    ) => {
      searchAbortRef.current?.abort();
      synthAbortRef.current?.abort();
      const controller = new AbortController();
      searchAbortRef.current = controller;

      setActiveTopic(topic);
      setActiveQuery("");
      setQueryInput("");
      setSearchData(null);
      setSearching(true);
      setSynthLoading(true);
      setSearchError(null);
      setSynthError(null);
      setFocusMode(false);
      setActiveCitation(null);
      setSelectMode(false);
      setCheckedIds([]);
      setDocHistory([]);
      setLiveStatus("正在加载专题结论与相关通知");

      try {
        const res = await getFeed(topic, nextFilters, {
          limit: 25,
          synthesisMode,
          includeSynthesis: true,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setFeedData(res);
        setSynthData(res.synthesis);
        setSelectedDoc((prev) => {
          if (res.hits.length === 0) return null;
          if (prev && res.hits.some((h) => h.doc_id === prev.doc_id)) return prev;
          return null;
        });
        setLiveStatus(`${res.topic_label}共找到约 ${res.total_candidates} 份文档`);
      } catch (err) {
        if (controller.signal.aborted) return;
        const message = err instanceof Error ? err.message : "专题加载失败";
        setSearchError(message);
        setSynthError(message);
        setLiveStatus(`专题加载失败：${message}`);
      } finally {
        if (searchAbortRef.current === controller) {
          setSearching(false);
          setSynthLoading(false);
        }
      }
    },
    [],
  );

  const executeSearch = useCallback(
    async (q: string, nextFilters: SearchFilters) => {
      const trimmed = q.trim();
      if (!trimmed) return;
      searchAbortRef.current?.abort();
      synthAbortRef.current?.abort();
      const searchCtrl = new AbortController();
      const synthCtrl = new AbortController();
      searchAbortRef.current = searchCtrl;
      synthAbortRef.current = synthCtrl;

      recordRecentQuery(trimmed);
      setActiveTopic(null);
      setFeedData(null);
      setActiveQuery(trimmed);
      setSearching(true);
      setSynthLoading(true);
      setSearchError(null);
      setSynthError(null);
      setFocusMode(false);
      setSynthData(null);
      setActiveCitation(null);
      setSelectMode(false);
      setCheckedIds([]);
      setDocHistory([]);
      setLiveStatus(`正在搜索“${trimmed}”并生成结论`);

      const searchTask = (async () => {
        try {
          const res = await searchDocs(trimmed, nextFilters, 25, searchCtrl.signal);
          if (searchCtrl.signal.aborted) return;
          setSearchData(res);
          setLiveStatus(`找到约 ${res.total_candidates} 份关于“${trimmed}”的文档`);
          setSelectedDoc((prev) => {
            if (res.hits.length === 0) return null;
            if (prev && res.hits.some((h) => h.doc_id === prev.doc_id)) return prev;
            return null;
          });
        } catch (err) {
          if (searchCtrl.signal.aborted) return;
          const message = err instanceof Error ? err.message : "搜索失败";
          setSearchError(message);
          setLiveStatus(`搜索失败：${message}`);
        } finally {
          if (searchAbortRef.current === searchCtrl) {
            setSearching(false);
          }
        }
      })();

      const synthTask = (async () => {
        try {
          const res = await synthesizeDocs(
            {
              query: trimmed,
              mode: "extractive",
              filters: nextFilters,
              top_k: 6,
            },
            synthCtrl.signal,
          );
          if (synthCtrl.signal.aborted) return;
          setSynthData(res);
        } catch (err) {
          if (synthCtrl.signal.aborted) return;
          const message = err instanceof Error ? err.message : "要点整理失败";
          setSynthError(message);
        } finally {
          if (synthAbortRef.current === synthCtrl) {
            setSynthLoading(false);
          }
        }
      })();

      await Promise.allSettled([searchTask, synthTask]);
    },
    [recordRecentQuery],
  );

  const openDocumentById = useCallback(
    async (
      docIdOrRowKey: string,
      preferredTab: "text" | "pdf" | "relations" = "text",
      citationToFocus: SynthesisCitation | null = null,
      pushCurrentToHistory = false,
    ) => {
      docAbortRef.current?.abort();
      const controller = new AbortController();
      docAbortRef.current = controller;

      const currentDoc = selectedDocRef.current;
      const currentTab = inspectorTabRef.current;
      if (pushCurrentToHistory && currentDoc && currentDoc.doc_id !== docIdOrRowKey) {
        setDocHistory((prev) =>
          [...prev, { docId: currentDoc.doc_id, title: currentDoc.title, tab: currentTab }].slice(-15),
        );
      } else if (!pushCurrentToHistory) {
        setDocHistory([]);
      }

      setDocLoading(true);
      setActiveCitation(citationToFocus);
      setInspectorTab(preferredTab);
      try {
        const fullDoc = await getDocument(docIdOrRowKey, filters.backend, controller.signal);
        if (controller.signal.aborted) return;
        setSelectedDoc(fullDoc);
        if (preferredTab === "pdf" && !(fullDoc.doc_type === "pdf" && fullDoc.file_preview_url)) {
          setInspectorTab("text");
        } else if (
          preferredTab === "text" &&
          fullDoc.doc_type === "pdf" &&
          fullDoc.parse_status === "unreadable_scan" &&
          fullDoc.file_preview_url
        ) {
          setInspectorTab("pdf");
        }
      } catch {
        if (controller.signal.aborted) return;
        // leave current doc intact
      } finally {
        if (docAbortRef.current === controller) {
          setDocLoading(false);
        }
      }
    },
    [filters.backend],
  );

  const handleGoBackDoc = useCallback(async () => {
    if (docHistory.length === 0) return;
    const prev = docHistory[docHistory.length - 1];
    setDocHistory((h) => h.slice(0, -1));
    docAbortRef.current?.abort();
    const controller = new AbortController();
    docAbortRef.current = controller;
    setDocLoading(true);
    setActiveCitation(null);
    setInspectorTab(prev.tab);
    try {
      const fullDoc = await getDocument(prev.docId, filters.backend, controller.signal);
      if (controller.signal.aborted) return;
      setSelectedDoc(fullDoc);
      if (prev.tab === "pdf" && !(fullDoc.doc_type === "pdf" && fullDoc.file_preview_url)) {
        setInspectorTab("text");
      }
    } catch {
      // ignore
    } finally {
      if (docAbortRef.current === controller) {
        setDocLoading(false);
      }
    }
  }, [docHistory, filters.backend]);

  const triggerSynthesis = useCallback(
    async (
      mode: "extractive" | "llm",
      explicitDocIds?: string[],
      overrideQuery?: string,
      overrideFilters?: SearchFilters,
    ) => {
      const q = (overrideQuery ?? (activeQuery || queryInput.trim())).trim();
      const flt = overrideFilters ?? filters;
      if (!q) return;
      synthAbortRef.current?.abort();
      const controller = new AbortController();
      synthAbortRef.current = controller;
      setSynthLoading(true);
      setSynthError(null);
      setFocusMode(false);
      setLiveStatus(mode === "llm" ? "正在用 AI 深度梳理要点" : "正在整理多文档要点");
      try {
        const res = await synthesizeDocs(
          {
            query: q,
            mode,
            doc_ids: explicitDocIds,
            filters: flt,
            top_k: 6,
          },
          controller.signal,
        );
        if (controller.signal.aborted) return;
        setSynthData(res);
        setLiveStatus(`要点已生成，含 ${res.citations.length} 份原文依据`);
        if (res.citations.length > 0 && !selectedDocRef.current) {
          void openDocumentById(res.citations[0].doc_id, "text", res.citations[0], false);
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        const message = err instanceof Error ? err.message : "要点整理失败";
        setSynthError(message);
        setLiveStatus(`要点整理失败：${message}`);
      } finally {
        if (synthAbortRef.current === controller) {
          setSynthLoading(false);
        }
      }
    },
    [activeQuery, filters, openDocumentById, queryInput],
  );

  // Global keyboard shortcuts: `⌘K` palette, `/` focus composer, `j`/`k` cycle results, `Esc` step back
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }

      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);

      if (e.key === "Escape") {
        if (paletteOpen || sourcesOpen) return;
        if (focusMode) {
          setFocusMode(false);
          return;
        }
        if (selectedDoc) {
          setSelectedDoc(null);
          setDocHistory([]);
          return;
        }
        return;
      }

      if (inInput || sourcesOpen || paletteOpen) return;

      if (e.key === "/") {
        e.preventDefault();
        e.stopPropagation();
        slashGuardUntilRef.current = performance.now() + 160;
        if (activeQuery || activeTopic) {
          dockInputRef.current?.focus();
          dockInputRef.current?.select();
        } else {
          heroTextareaRef.current?.focus();
          heroTextareaRef.current?.select();
        }
        return;
      }

      const activeHits = activeTopic ? feedData?.hits || [] : searchData?.hits || [];
      if ((e.key === "j" || e.key === "k") && (activeQuery || activeTopic) && activeHits.length > 0) {
        e.preventDefault();
        const curIdx = selectedDoc ? activeHits.findIndex((h) => h.doc_id === selectedDoc.doc_id) : -1;
        const nextIdx =
          e.key === "j"
            ? Math.min(activeHits.length - 1, curIdx + 1)
            : curIdx <= 0
              ? 0
              : curIdx - 1;
        const nextHit = activeHits[nextIdx];
        if (nextHit) {
          void openDocumentById(nextHit.doc_id || nextHit.row_key, "text", null, false);
        }
      }
    };
    const onBeforeInput = (e: Event) => {
      const ie = e as InputEvent;
      if (ie.data === "/" && performance.now() < slashGuardUntilRef.current) {
        e.preventDefault();
        slashGuardUntilRef.current = 0;
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("beforeinput", onBeforeInput, true);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("beforeinput", onBeforeInput, true);
    };
  }, [activeQuery, activeTopic, feedData?.hits, focusMode, openDocumentById, paletteOpen, searchData, selectedDoc, sourcesOpen]);

  const handleQueryInputChange = useCallback(
    (nextVal: string) => {
      if (performance.now() < slashGuardUntilRef.current && nextVal === "/") {
        slashGuardUntilRef.current = 0;
        window.requestAnimationFrame(() => {
          if (activeQuery || activeTopic) {
            dockInputRef.current?.select();
          } else {
            heroTextareaRef.current?.select();
          }
        });
        return;
      }
      setQueryInput(nextVal);
    },
    [activeQuery, activeTopic],
  );

  const updateFilter = <K extends keyof SearchFilters>(key: K, value: SearchFilters[K]) => {
    const next = { ...filters, [key]: value };
    setFilters(next);
    if (activeQuery) {
      void executeSearch(activeQuery, next);
    } else if (activeTopic) {
      void executeFeed(activeTopic, next);
    }
  };

  const clearAllFilters = () => {
    const clean = {
      ...DEFAULT_FILTERS,
      backend: filters.backend,
      sort_by: activeTopic ? ("newest" as const) : DEFAULT_FILTERS.sort_by,
    };
    setFilters(clean);
    if (activeQuery) {
      void executeSearch(activeQuery, clean);
    } else if (activeTopic) {
      void executeFeed(activeTopic, clean);
    }
  };

  const handleResetHome = () => {
    searchAbortRef.current?.abort();
    docAbortRef.current?.abort();
    synthAbortRef.current?.abort();
    setQueryInput("");
    setActiveQuery("");
    setActiveTopic(null);
    setFeedData(null);
    setFilters(DEFAULT_FILTERS);
    setFocusMode(false);
    setSearching(false);
    setDocLoading(false);
    setSynthLoading(false);
    setSearchData(null);
    setSearchError(null);
    setSelectedDoc(null);
    setDocHistory([]);
    setSynthData(null);
    setSynthError(null);
    setSelectMode(false);
    setCheckedIds([]);
    setActiveCitation(null);
    setLiveStatus("");
  };

  const handleSelectCitation = (cit: SynthesisCitation) => {
    setActiveCitation(cit);
    setFocusMode(false);
    if (selectedDoc && selectedDoc.doc_id === cit.doc_id) {
      setInspectorTab("text");
    } else {
      void openDocumentById(cit.doc_id, "text", cit, false);
    }
  };

  const activeFilterCount =
    (filters.site_id ? 1 : 0) +
    (filters.dept_type ? 1 : 0) +
    (filters.doc_type ? 1 : 0) +
    (filters.doc_kind ? 1 : 0) +
    (filters.year.trim() ? 1 : 0) +
    (filters.opportunity_only ? 1 : 0) +
    (filters.attachments_only ? 1 : 0) +
    (filters.sort_by === "newest" && !activeTopic ? 1 : 0);

  const inWorkspaceMode = Boolean(activeQuery || activeTopic);

  const commandPalette = (
    <CommandPalette
      open={paletteOpen}
      onOpenChange={setPaletteOpen}
      sources={sources}
      presets={PRESET_QUERIES}
      onRunSearch={(q, mode, kind) => {
        const nextF = kind !== undefined ? { ...filters, doc_kind: kind } : filters;
        setFilters(nextF);
        setQueryInput(q);
        void executeSearch(q, nextF);
        if (mode === "answer") {
          void triggerSynthesis("extractive", undefined, q, nextF);
        }
      }}
      onSelectSite={(sid) => {
        const nextF = {
          ...filters,
          site_id: sid,
          sort_by: activeQuery ? filters.sort_by : ("newest" as const),
        };
        setFilters(nextF);
        if (activeQuery) {
          void executeSearch(activeQuery, nextF);
        } else {
          void executeFeed(activeTopic || "all", nextF);
        }
      }}
      onOpenSources={() => setSourcesOpen(true)}
    />
  );

  const sourcesDialog = (
    <SourcesDialog
      open={sourcesOpen}
      health={health}
      stats={stats}
      sources={sources}
      backendMode={filters.backend}
      onChangeBackend={(m) => updateFilter("backend", m)}
      onSelectSite={(sid) => {
        const next = {
          ...filters,
          site_id: sid,
          sort_by: activeQuery ? filters.sort_by : ("newest" as const),
        };
        setFilters(next);
        if (activeQuery) {
          void executeSearch(activeQuery, next);
        } else {
          void executeFeed(activeTopic || "all", next);
        }
      }}
      onClose={() => setSourcesOpen(false)}
    />
  );

  if (!inWorkspaceMode) {
    return (
      <TooltipProvider delayDuration={250}>
        <div className="flex min-h-dvh flex-col bg-background">
          <a
            href="#main-content"
            className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-primary focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground focus:shadow-md"
          >
            跳到主要内容
          </a>
          <Header
            inSearchMode={false}
            siteCount={sources.length || undefined}
            onResetHome={handleResetHome}
            onOpenSources={() => setSourcesOpen(true)}
          />

          <main
            id="main-content"
            tabIndex={-1}
            className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center px-4 pt-4 pb-10 focus:outline-none"
          >
            <section className="w-full space-y-6" aria-label="校内文档搜索">
              <div className="space-y-1.5 text-center">
                <h1 className="text-2xl font-semibold tracking-tight text-balance text-foreground sm:text-[28px]">
                  搜中科大通知、制度与申请表
                </h1>
                <p className="text-sm text-muted-foreground">
                  覆盖教务、研究生院与各院系官网，支持在线阅读与附件直达
                </p>
              </div>

              <SearchComposer
                variant="hero"
                value={queryInput}
                attachmentsOnly={filters.attachments_only}
                searching={searching}
                textareaRef={heroTextareaRef}
                onChange={handleQueryInputChange}
                onToggleAttachmentsOnly={() =>
                  setFilters({ ...filters, attachments_only: !filters.attachments_only })
                }
                onSubmit={() => void executeSearch(queryInput, filters)}
              />

              <ActionChips
                recentQueries={recentQueries}
                onSelectTopic={(topic) => {
                  const nextF = { ...filters, sort_by: "newest" as const };
                  setFilters(nextF);
                  void executeFeed(topic, nextF);
                }}
                onSelectPrompt={(q, kind) => {
                  const nextF = kind ? { ...filters, doc_kind: kind } : filters;
                  setFilters(nextF);
                  setQueryInput(q);
                  void executeSearch(q, nextF);
                }}
                onSelectRecent={(q) => {
                  setQueryInput(q);
                  void executeSearch(q, filters);
                }}
                onClearRecent={clearRecentQueries}
              />
            </section>
          </main>

          <footer className="px-4 py-4 text-center text-xs text-muted-foreground tabular-nums">
            <button
              type="button"
              onClick={() => setSourcesOpen(true)}
              className="hover:text-foreground hover:underline"
            >
              覆盖 {sources.length || 26} 个校内官网 · 查看收录范围
            </button>
          </footer>

          {commandPalette}
          {sourcesDialog}
          <div role="status" aria-live="polite" className="sr-only">
            {liveStatus}
          </div>
        </div>
      </TooltipProvider>
    );
  }

  const activeHits = activeTopic ? feedData?.hits || [] : searchData?.hits || [];
  const activeTotal = activeTopic ? feedData?.total_candidates || 0 : searchData?.total_candidates || 0;
  const activeTerms = activeTopic ? [] : searchData?.terms || [];
  const topicLabel = activeTopic ? feedData?.topic_label || "专题浏览" : null;

  const hasInspector = Boolean(selectedDoc || docLoading);
  const hasSynthesis = Boolean(synthData || synthLoading || synthError);

  const resultsPane = (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-3 pb-8 md:px-6">
        <div className="mx-auto max-w-[760px] space-y-4">
          <h1 className="sr-only">
            {activeQuery ? `${activeQuery} 的搜索结果` : `${topicLabel || "全校动态"}专题汇总`}
          </h1>

          <div className="border-b border-border/70 pb-3">
            <FilterBar
              filters={filters}
              stats={stats}
              sources={sources}
              activeCount={activeFilterCount}
              activeTopic={activeTopic}
              onSelectTopic={(topic) => {
                const nextF =
                  activeTopic === null && filters.sort_by === "relevance"
                    ? { ...filters, sort_by: "newest" as const }
                    : filters;
                if (nextF !== filters) setFilters(nextF);
                void executeFeed(topic, nextF);
              }}
              onUpdateFilter={updateFilter}
              onClearAll={clearAllFilters}
            />
          </div>

          <SynthesisPanel
            data={synthData}
            loading={synthLoading}
            error={synthError}
            heading={
              activeTopic
                ? feedData?.topic_label
                  ? `专题结论 · ${feedData.topic_label}`
                  : "专题结论"
                : "检索结论"
            }
            llmConfigured={Boolean(health?.llm_configured)}
            activeCitationIndex={activeCitation?.index ?? null}
            onSelectCitation={handleSelectCitation}
            onOpenDocId={(id, tab) => void openDocumentById(id, tab ?? "text", null, false)}
            onRetryWithLlm={() => {
              if (activeTopic) {
                void executeFeed(activeTopic, filters, "llm");
              } else {
                void triggerSynthesis("llm", checkedIds.length > 0 ? checkedIds : undefined);
              }
            }}
            onClose={() => {
              setSynthData(null);
              setSynthError(null);
              setActiveCitation(null);
            }}
          />

          <ResultList
            query={activeQuery}
            topicLabel={topicLabel}
            terms={activeTerms}
            totalCandidates={activeTotal}
            hits={activeHits}
            loading={searching}
            error={searchError}
            hasSynthesis={hasSynthesis}
            hasActiveFilters={activeFilterCount > 0}
            selectMode={selectMode}
            selectedDocId={selectedDoc?.doc_id || null}
            checkedIds={checkedIds}
            filters={filters}
            sources={sources}
            onToggleSelectMode={() => {
              setSelectMode((v) => !v);
              setCheckedIds([]);
            }}
            onToggleChecked={(did) =>
              setCheckedIds((prev) =>
                prev.includes(did) ? prev.filter((x) => x !== did) : [...prev, did],
              )
            }
            onSelectDoc={(hit, tab) =>
              void openDocumentById(hit.doc_id || hit.row_key, tab ?? "text", null, false)
            }
            onOpenDocId={(id, tab) => void openDocumentById(id, tab ?? "text", null, false)}
            onTriggerSynthesis={() =>
              void triggerSynthesis("extractive", checkedIds.length > 0 ? checkedIds : undefined)
            }
            onSynthesizeChecked={() => void triggerSynthesis("extractive", checkedIds)}
            onResetFilters={clearAllFilters}
            onRetrySearch={() => {
              if (activeTopic) {
                void executeFeed(activeTopic, filters);
              } else {
                void executeSearch(activeQuery, filters);
              }
            }}
          />
        </div>
      </div>
    </div>
  );

  const inspectorNode = (
    <DocInspector
      doc={selectedDoc}
      loading={docLoading}
      activeTab={inspectorTab}
      focusMode={focusMode}
      modalOverlayOpen={sourcesOpen || paletteOpen}
      canGoBack={docHistory.length > 0}
      previousTitle={docHistory[docHistory.length - 1]?.title}
      activeCitation={activeCitation}
      searchTerms={searchData?.terms || []}
      onTabChange={setInspectorTab}
      onToggleFocus={() => setFocusMode((v) => !v)}
      onGoBack={() => void handleGoBackDoc()}
      onOpenDocId={(did, tab) => {
        setFocusMode(false);
        void openDocumentById(did, tab ?? "text", null, true);
      }}
      onClose={() => {
        setFocusMode(false);
        setSelectedDoc(null);
        setDocHistory([]);
      }}
    />
  );

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-dvh flex-col overflow-hidden bg-background">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-primary focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground focus:shadow-md"
        >
          跳到主要内容
        </a>
        <Header
          inSearchMode={true}
          siteCount={sources.length || undefined}
          searchSlot={
            <SearchComposer
              variant="topbar"
              value={queryInput}
              searching={searching}
              inputRef={dockInputRef}
              onChange={handleQueryInputChange}
              onSubmit={() => {
                const nextF =
                  activeTopic && filters.sort_by === "newest"
                    ? { ...filters, sort_by: "relevance" as const }
                    : filters;
                if (nextF !== filters) setFilters(nextF);
                void executeSearch(queryInput, nextF);
              }}
            />
          }
          onResetHome={handleResetHome}
          onOpenSources={() => setSourcesOpen(true)}
        />

        {isDesktop ? (
          <main id="main-content" tabIndex={-1} className="flex min-h-0 flex-1 overflow-hidden focus:outline-none">
            {hasInspector ? (
              focusMode ? (
                <div className="h-full min-w-0 flex-1">{inspectorNode}</div>
              ) : (
                <ResizablePanelGroup orientation="horizontal" className="h-full w-full">
                  <ResizablePanel id="results" defaultSize="54%" minSize="34%">
                    {resultsPane}
                  </ResizablePanel>
                  <ResizableHandle withHandle />
                  <ResizablePanel id="inspector" defaultSize="46%" minSize="30%">
                    {inspectorNode}
                  </ResizablePanel>
                </ResizablePanelGroup>
              )
            ) : (
              <div className="h-full min-w-0 flex-1">{resultsPane}</div>
            )}
          </main>
        ) : (
          <main id="main-content" tabIndex={-1} className="flex min-h-0 flex-1 flex-col overflow-hidden focus:outline-none">
            {hasInspector ? inspectorNode : resultsPane}
          </main>
        )}

        {commandPalette}
        {sourcesDialog}
        <div role="status" aria-live="polite" className="sr-only">
          {liveStatus}
        </div>
      </div>
    </TooltipProvider>
  );
}
