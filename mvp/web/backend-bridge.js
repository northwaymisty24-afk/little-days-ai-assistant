(() => {
  "use strict";
  if (!journalLive) return;

  const localToday = () => new Date().toLocaleDateString("sv-SE", {timeZone: "Asia/Shanghai"});
  const clock = () =>
    new Date().toLocaleTimeString("zh-CN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false
    });
  let backendConnected = false;

  function markBackendState(taskCount = null) {
    if (!backendConnected) return;
    const side = document.querySelector(".side-foot");
    if (side) {
      side.innerHTML = '微信待办已同步<br><a href="/records">查看同步记录</a>';
    }
    document.querySelectorAll(".pagehead p").forEach((node) => {
      if (node.textContent.includes("示例数据")) {
        node.textContent =
          taskCount === 0
            ? "小日子 · 已连接本地后端 · 今日暂无事项"
            : "小日子 · 已连接本地后端";
      }
    });
  }

  function status(text, tone = "ok") {
    let node = document.getElementById("backend-bridge-status");
    if (!node) {
      node = document.createElement("div");
      node.id = "backend-bridge-status";
      Object.assign(node.style, {
        position: "fixed",
        top: "12px",
        right: "12px",
        zIndex: "20",
        maxWidth: "min(92vw, 420px)",
        padding: "8px 12px",
        borderRadius: "12px",
        fontSize: "13px",
        lineHeight: "1.45",
        boxShadow: "0 4px 18px #493c2015",
        pointerEvents: "none"
      });
      document.body.appendChild(node);
    }
    node.textContent = text;
    node.style.background = tone === "error" ? "#fff1ed" : "#e6eee3";
    node.style.color = tone === "error" ? "#884b37" : "#365745";
    window.setTimeout(() => {
      if (node.textContent === text) node.remove();
    }, 5000);
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options
    });
    let body;
    try {
      body = await response.json();
    } catch {
      body = { message: `HTTP ${response.status}` };
    }
    if (!response.ok) {
      throw new Error(body.message || body.code || `HTTP ${response.status}`);
    }
    return body;
  }

  function apiTaskToUi(task) {
    const done = task.status === "done";
    const payload = JSON.parse(task.payload_json || "{}") || {};
    const scheduled = task.scheduled_on || task.occurred_on || localToday();
    // Older rows used due_at for the execution time when both dates matched.
    const legacyExecution = task.occurred_on && !payload.due_on
      && !payload.planned_start_at && task.due_at
      && new Date(task.due_at).toLocaleDateString("sv-SE", {timeZone: "Asia/Shanghai"}) === task.occurred_on;
    const deadline = !legacyExecution && (task.due_at || payload.due_on);
    const hasExecutionDate = task.occurred_on && !(payload.due_on === task.occurred_on && deadline);
    const date = hasExecutionDate || payload.planned_start_at || !deadline ? scheduled : "";
    const formatTime = (value) => value ? new Date(value).toLocaleTimeString("zh-CN", {
      hour: "2-digit", minute: "2-digit", timeZone: "Asia/Shanghai", hour12: false
    }) : "";
    return {
      id: `api-${task.record_id}`,
      apiRecordId: task.record_id,
      title: task.title || task.content || "未命名事项",
      date,
      time: formatTime(payload.planned_start_at || (legacyExecution ? task.due_at : null)),
      done,
      completedOn: done ? date : "",
      completion: done
        ? {date, time: "", via: "backend"}
        : null,
      source: task.content || "",
      quadrant: "",
      steps: [],
      dueDate: deadline ? (task.due_at
        ? new Date(task.due_at).toLocaleDateString("sv-SE", {timeZone: "Asia/Shanghai"})
        : payload.due_on) : "",
      dueTime: deadline ? formatTime(task.due_at) : "",
      reminderDate: "",
      reminderTime: "",
      repeat: "",
      undelivered: []
    };
  }

  async function loadBackendTasks() {
    const day = localToday();
    const query = new URLSearchParams({date: shiftDay(day, -31), through: shiftDay(day, 62)});
    const body = await requestJson("/api/v1/tasks?" + query);
    const tasks = (body.data?.tasks || []).filter(task => !["revoked", "cancelled"].includes(task.status));
    backendConnected = true;
    state.tasks = [...state.tasks.filter(task => !task.apiRecordId), ...tasks.map(apiTaskToUi)];
    state.dayOrder = state.dayOrder || {};
    save();
    render();
    markBackendState(tasks.length);
    return tasks.filter(task => task.scheduled_on === day).length;
  }

  function appendChat(role, text, channel = "H5") {
    state.chat = state.chat || [];
    state.chat.push({
      role,
      text,
      channel,
      time: clock()
    });
  }

  window.addEventListener(
    "click",
    async (event) => {
      const button = event.target.closest?.('[data-submit="chat-form"]');
      const check = event.target.closest?.("[data-check]");
      const task = check && state.tasks.find(item => item.id === check.dataset.check);
      if (task?.apiRecordId) {
        event.preventDefault();
        event.stopImmediatePropagation();
        check.disabled = true;
        try {
          await requestJson("/api/v1/corrections", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
              source_message_id: crypto.randomUUID(),
              target_record_id: task.apiRecordId,
              content: task.done ? "恢复待办" : "标记完成",
              changes: {status: task.done ? "pending" : "done"}
            })
          });
          await loadBackendTasks();
        } catch (error) {
          status(error.message, "error");
        } finally {
          check.disabled = false;
        }
        return;
      }
      if (!button) return;
      const form = document.getElementById("chat-form");
      const textarea = form?.querySelector("textarea");
      const content = textarea?.value.trim() || "";
      if (!content) return;

      event.preventDefault();
      event.stopPropagation();
      event.stopImmediatePropagation();
      button.disabled = true;
      try {
        const response = await requestJson("/api/v1/turns", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            source: "h5",
            source_message_id: crypto.randomUUID(),
            content
          })
        });
        appendChat("user", content);
        appendChat(
          "assistant",
          response.data?.reply_text || "消息已收到。",
          "本地后端"
        );
        textarea.value = "";
        save();
        render();
        await loadBackendTasks();
        status("已通过本地后端保存");
      } catch (error) {
        status(`发送失败：${error.message}`, "error");
      } finally {
        button.disabled = false;
      }
    },
    true
  );

  requestJson("/api/v1/session")
    .then(({data}) => {
      if (!data?.authenticated || !data.user_id) throw new Error("请从微信打开新的登录链接");
      storageKey = "little-days-journal:" + data.user_id;
      state = readState();
      state.nightDate = today;
      return loadBackendTasks();
    })
    .then((count) => {
      status(
        count
          ? `已连接本地后端，载入 ${count} 条真实事项`
          : "已连接本地后端；今天暂无事项，其他栏目仍是原型数据"
      );
    })
    .catch((error) => {
      backendConnected = false;
      status(error.message, "error");
    });

  const bridgeBaseRender = render;
  render = function() {
    bridgeBaseRender();
    markBackendState(state.tasks?.length ?? null);
  };
})();
