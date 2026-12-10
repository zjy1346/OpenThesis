import { useEffect, useState } from "react";
import { getBackendInitializationStatus } from "../backend";
import { formatElapsedTime } from "../features/research/researchProgress";

const COPY = {
  en: {
    initializing: "Initializing the research core", waiting: "Preparing local data; the window remains available. History will load separately.", backupPages: "Backup pages",
    stages: { checking_schema: "Checking database schema", checking_integrity: "Checking data integrity", backing_up: "Backing up local data", migrating_schema: "Migrating database schema", backfilling_facts: "Backfilling financial facts", building_read_models: "Building research views", storage_ready: "Local storage ready", preparing_services: "Preparing local services", ready: "Ready" },
  },
  "zh-CN": {
    initializing: "正在初始化研究核心", waiting: "正在准备本地数据，窗口仍可操作；历史报告将单独加载。", backupPages: "备份页数",
    stages: { checking_schema: "检查数据库结构", checking_integrity: "校验数据完整性", backing_up: "备份本地数据", migrating_schema: "迁移数据库结构", backfilling_facts: "回填财务事实", building_read_models: "构建研究视图", storage_ready: "本地存储已就绪", preparing_services: "准备本地服务", ready: "已就绪" },
  },
  "zh-Hant": {
    initializing: "正在初始化研究核心", waiting: "正在準備本地資料，視窗仍可操作；歷史報告將另行載入。", backupPages: "備份頁數",
    stages: { checking_schema: "檢查資料庫結構", checking_integrity: "檢查資料完整性", backing_up: "備份本地資料", migrating_schema: "遷移資料庫結構", backfilling_facts: "回填財務事實", building_read_models: "建立研究檢視", storage_ready: "本地儲存已就緒", preparing_services: "準備本地服務", ready: "已就緒" },
  },
};

const startupActions: Record<string, readonly [string, string, string]> = {
  CORE_SIDECAR_MISSING: ["The research core is missing. Extract the entire ZIP to a new local folder and reopen OpenThesis.", "缺少研究核心。请将整个 ZIP 解压到新的本地文件夹，再打开 OpenThesis。", "缺少研究核心。請將整個 ZIP 解壓縮到新的本機資料夾，再開啟 OpenThesis。"],
  CORE_RUNTIME_UNAVAILABLE: ["The research core runtime is unavailable. Extract the entire ZIP to a local folder you can write to, then reopen OpenThesis.", "研究核心的运行库不可用。请将整个 ZIP 解压到可写的本地文件夹，再打开 OpenThesis。", "研究核心的執行階段程式庫無法使用。請將整個 ZIP 解壓縮到可寫入的本機資料夾，再開啟 OpenThesis。"],
  CORE_SPAWN_FAILED: ["Windows could not start the research core. Check Windows Security protection history for OpenThesis, then retry.", "Windows 未能启动研究核心。请在 Windows 安全中心的保护历史记录中查看是否有 OpenThesis 相关记录，然后重试。", "Windows 無法啟動研究核心。請在 Windows 安全性的保護歷程記錄中查看是否有 OpenThesis 相關記錄，然後重試。"],
  CORE_STARTUP_EXITED: ["The research core closed before it was ready. Close OpenThesis and reopen it from the fully extracted folder.", "研究核心在就绪前退出。请关闭 OpenThesis，再从完整解压的文件夹重新打开。", "研究核心在就緒前結束。請關閉 OpenThesis，再從完整解壓縮的資料夾重新開啟。"],
  CORE_STARTUP_TIMEOUT: ["The research core did not respond in time. Close other OpenThesis windows, then retry.", "研究核心未在启动时限内响应。请关闭其他 OpenThesis 窗口，然后重试。", "研究核心未在啟動期限內回應。請關閉其他 OpenThesis 視窗，然後重試。"],
  CORE_STARTUP_PROTOCOL: ["The desktop and research core could not connect. Extract a fresh copy of the full ZIP into a new folder and reopen it.", "桌面程序和研究核心未能完成连接。请将同一个 ZIP 完整解压到新文件夹，再重新打开。", "桌面程式和研究核心無法完成連線。請將同一個 ZIP 完整解壓縮到新資料夾，再重新開啟。"],
};

export function startupAction(code: string | undefined, language: string) {
  const entry = code ? startupActions[code] : undefined;
  return entry?.[language === "en" ? 0 : language === "zh-Hant" ? 2 : 1];
}

export function CoreStartup({ language }: { language: string }) {
  const [elapsed, setElapsed] = useState(0);
  const [snapshot, setSnapshot] = useState<Awaited<ReturnType<typeof getBackendInitializationStatus>> | null>(null);
  useEffect(() => {
    let active = true;
    let inFlight = false;
    const started = performance.now();
    const timer = window.setInterval(() => {
      setElapsed(Math.floor((performance.now() - started) / 1000));
      if (inFlight) return;
      inFlight = true;
      void (async () => {
        try {
          const status = await getBackendInitializationStatus();
          if (active && status) setSnapshot(status);
        } catch { /* Bootstrap owns connection errors; this never restarts it. */ }
        finally { inFlight = false; }
      })();
    }, 500);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  const copy = COPY[language === "en" ? "en" : language === "zh-Hant" ? "zh-Hant" : "zh-CN"];
  const stage = snapshot?.stage ? copy.stages[snapshot.stage as keyof typeof copy.stages] : undefined;
  const backupProgress = snapshot?.stage === "backing_up"
    && Number.isInteger(snapshot.completed_units) && Number.isInteger(snapshot.total_units)
    && (snapshot.completed_units ?? -1) >= 0 && (snapshot.total_units ?? 0) > 0
    && (snapshot.completed_units ?? Number.MAX_SAFE_INTEGER) <= (snapshot.total_units ?? -1)
    ? `${copy.backupPages}: ${snapshot.completed_units} / ${snapshot.total_units}` : undefined;
  return <div className="bootstrap-shell" role="status" aria-label="OpenThesis" aria-busy="true">
    <strong>OpenThesis</strong>
    {elapsed > 0 && <><span>{copy.initializing}</span><time>{formatElapsedTime(elapsed)}</time></>}
    {stage && <small className="bootstrap-stage" aria-live="polite">{stage}</small>}
    {backupProgress && <small className="bootstrap-stage-progress">{backupProgress}</small>}
    {!stage && snapshot?.phase === "starting" && elapsed >= 3 && <small>{copy.waiting}</small>}
  </div>;
}
