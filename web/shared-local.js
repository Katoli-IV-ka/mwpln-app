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

  window.sharedPlannerLocal = async function () {
    try {
      if (shared !== false && !planLocal.getItem(importKey)) {
        const blocks = JSON.parse(planLocal.getItem(blocksKey) || "[]");
        const goal = planLocal.getItem(goalKey) || "";
        await assistantJSON("/local/import", "POST", {
          blocks: Array.isArray(blocks) ? blocks.filter(block => typeof block === "string" ? block.trim() : block?.name?.trim()).slice(0, 200) : [],
          goal: goal === "Добавить цель" ? "" : goal.slice(0, 1000),
          week: today(),
        });
        planLocal.setItem(importKey, "1");
      }
      if (shared !== false) return await assistantJSON("/local/" + today());
    } catch (error) {
      if (error.status !== 404) throw error;
      shared = false;
    }
    return null;
  };
})();
