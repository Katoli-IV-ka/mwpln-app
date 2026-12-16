(() => {
  const blocksKey = "home-custom-blocks-v1";
  const goalKey = "assistant-bot-week-goal";
  const importKey = "assistant-local-import-v1";
  const today = () => window.planDate(new Date());
  let shared;

  window.assistantJSON = (path, method, body) => planRequest("/api/assistant" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  window.sharedPlannerLocal = async function (day = today()) {
    try {
      if (shared !== false && !planLocal.getItem(importKey)) {
        const current = today();
        const dates = JSON.parse(planLocal.getItem(blocksKey + ":days") || "[]");
        const goal = planLocal.getItem(goalKey) || "";
        for (const date of new Set([current, ...dates])) {
          const blocks = JSON.parse(planLocal.getItem(blocksKey + ":" + date)
            ?? (date === current ? planLocal.getItem(blocksKey) : null) ?? "[]");
          await assistantJSON("/local/import", "POST", {
            blocks: Array.isArray(blocks) ? blocks.filter(block => typeof block === "string" ? block.trim() : block?.name?.trim()).slice(0, 200) : [],
            goal: date !== current || goal === "Добавить цель" ? "" : goal.slice(0, 1000),
            week: date,
          });
        }
        planLocal.setItem(importKey, "1");
      }
      if (shared !== false) return await assistantJSON("/local/" + day);
    } catch (error) {
      if (error.status !== 404) throw error;
      shared = false;
    }
    return null;
  };
})();
