import { useEffect, useRef, useState } from "react";
import { finishWindowClose, listenForWindowClose, listConfiguredModels, listResearchTasks } from "../backend";
import type { TaskModelChoice } from "../features/tasks/TaskDetail";
import { modelEligibility } from "../modelEligibility";

type CloseAction = "minimize" | "exit";

export function useTaskWindow(tasksVisible: boolean, setQuickOpen: (open: boolean) => void) {
  const [taskModels, setTaskModels] = useState<TaskModelChoice[]>([]);
  const [closePrompt, setClosePrompt] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeError, setCloseError] = useState<CloseAction | null>(null);
  const busy = useRef(false);

  useEffect(() => {
    let active = true;
    const registered = listenForWindowClose(async () => {
      if (!active || busy.current) return;
      busy.current = true;
      try {
        const page = await listResearchTasks({ limit: 1 });
        if (!active) return;
        if (!Object.values(page.counts).some((count) => count > 0)) {
          await finishWindowClose("exit");
          return;
        }
      } catch {
        // If the task list is unavailable, leave the decision to the user.
      } finally {
        busy.current = false;
      }
      if (active) {
        setQuickOpen(false);
        setCloseError(null);
        setClosePrompt(true);
      }
    }).catch(() => undefined);
    return () => {
      active = false;
      void registered.then((unlisten) => unlisten?.());
    };
  }, [setQuickOpen]);

  useEffect(() => {
    if (!tasksVisible) return;
    let active = true;
    void listConfiguredModels().then((models) => {
      if (active) setTaskModels(models.filter((model) => modelEligibility(model, "text_chat").selectable));
    }).catch(() => { if (active) setTaskModels([]); });
    return () => { active = false; };
  }, [tasksVisible]);

  const dismissClose = () => {
    if (!busy.current) setClosePrompt(false);
  };
  const requestClose = async (action: CloseAction) => {
    if (busy.current) return;
    busy.current = true;
    setClosing(true);
    setCloseError(null);
    try {
      await finishWindowClose(action);
      if (action === "minimize") setClosePrompt(false);
    } catch {
      setCloseError(action);
    } finally {
      busy.current = false;
      setClosing(false);
    }
  };
  return { taskModels, closePrompt, closing, closeError, dismissClose, requestClose };
}
