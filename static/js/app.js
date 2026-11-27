/* =========================================================
   app.js
   Reimplementa em JS puro o que era feito pelos componentes
   Radix/React do projeto original:
     - Tabs (LoginPage)
     - Menu mobile (Layouts)
     - Toasts simples (sonner -> versão nativa)
   ========================================================= */

document.addEventListener("DOMContentLoaded", function () {
  initTabs();
  initMobileNav();
  initDialogs();
  initSearchFilters();
  initPillFilters();
  initAttachmentLists();
});

/* ---------- Dialog / Modal (equivalente ao Radix Dialog) ---------- */
// Marcação esperada:
// <button data-dialog-trigger="id-do-dialog">Abrir</button>
// <div data-dialog="id-do-dialog" class="hidden"> ...conteúdo... <button data-dialog-close>Fechar</button> </div>
function initDialogs() {
  function openDialog(id) {
    var dialog = document.querySelector('[data-dialog="' + id + '"]');
    if (!dialog) return;
    dialog.style.display = "flex";
    document.body.classList.add("overflow-hidden");
  }

  function closeDialog(dialog) {
    dialog.style.display = "none";
    document.body.classList.remove("overflow-hidden");
  }

  document.querySelectorAll("[data-dialog-trigger]").forEach(function (trigger) {
    trigger.addEventListener("click", function () {
      openDialog(trigger.dataset.dialogTrigger);
    });
  });

  document.querySelectorAll("[data-dialog]").forEach(function (dialog) {
    // fecha clicando no backdrop (o próprio wrapper, não no card interno)
    dialog.addEventListener("click", function (e) {
      if (e.target === dialog) closeDialog(dialog);
    });
    dialog.querySelectorAll("[data-dialog-close]").forEach(function (btn) {
      btn.addEventListener("click", function () { closeDialog(dialog); });
    });
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      document.querySelectorAll('[data-dialog]').forEach(function (dialog) {
        if (dialog.style.display === "flex") closeDialog(dialog);
      });
    }
  });
}

/* ---------- Filtro de busca em tabela ---------- */
// <input data-search-input="grupo">
// <tr data-search-row="grupo" data-search-text="nome turma...">
function initSearchFilters() {
  document.querySelectorAll("[data-search-input]").forEach(function (input) {
    var group = input.dataset.searchInput;
    input.addEventListener("input", function () {
      var term = input.value.trim().toLowerCase();
      document.querySelectorAll('[data-search-row="' + group + '"]').forEach(function (row) {
        var text = (row.dataset.searchText || "").toLowerCase();
        var matchesClassFilter = rowMatchesActivePill(row, group);
        row.classList.toggle("hidden", !(text.indexOf(term) !== -1 && matchesClassFilter));
      });
    });
  });
}

/* ---------- Filtro por "pills" (ex: turma 9ºA / 8ºB / Todas) ---------- */
// <button data-pill-filter="grupo" data-pill-value="9º A" data-state="inactive">
// <tr data-search-row="grupo" data-filter-tag="9º A">
function rowMatchesActivePill(row, group) {
  var active = document.querySelector('[data-pill-filter="' + group + '"][data-state="active"]');
  if (!active) return true;
  var value = active.dataset.pillValue;
  if (value === "all") return true;
  return row.dataset.filterTag === value;
}

function initPillFilters() {
  document.querySelectorAll("[data-pill-filter]").forEach(function (pill) {
    pill.addEventListener("click", function () {
      var group = pill.dataset.pillFilter;
      document.querySelectorAll('[data-pill-filter="' + group + '"]').forEach(function (p) {
        p.setAttribute("data-state", p === pill ? "active" : "inactive");
      });
      // reaplica busca + filtro de turma juntos
      var searchInput = document.querySelector('[data-search-input="' + group + '"]');
      var term = searchInput ? searchInput.value.trim().toLowerCase() : "";
      document.querySelectorAll('[data-search-row="' + group + '"]').forEach(function (row) {
        var text = (row.dataset.searchText || "").toLowerCase();
        row.classList.toggle("hidden", !(text.indexOf(term) !== -1 && rowMatchesActivePill(row, group)));
      });
    });
  });
}

/* ---------- Lista de anexos montada antes do submit do form ---------- */
// <div data-attachment-list>
//   <input data-attachment-name-input>
//   <button data-attachment-add>Adicionar</button>
//   <ul data-attachment-items></ul>
//   <template data-attachment-hidden-name="attachments"></template>
// </div>
// Cada item vira um <input type="hidden" name="attachments"> dentro do form,
// pra chegar como request.POST.getlist('attachments') no Django.
function initAttachmentLists() {
  document.querySelectorAll("[data-attachment-list]").forEach(function (box) {
    var nameInput = box.querySelector("[data-attachment-name-input]");
    var addBtn = box.querySelector("[data-attachment-add]");
    var itemsEl = box.querySelector("[data-attachment-items]");
    var hiddenFieldName = box.dataset.attachmentHiddenName || "attachments";

    function addItem(name) {
      var li = document.createElement("li");
      li.className = "flex items-center gap-2 p-2 bg-gray-50 rounded text-sm";

      var hidden = document.createElement("input");
      hidden.type = "hidden";
      hidden.name = hiddenFieldName;
      hidden.value = name;

      var label = document.createElement("span");
      label.className = "flex-1";
      label.textContent = name;

      var removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.textContent = "Remover";
      removeBtn.className = "text-xs text-muted-foreground hover:text-destructive";
      removeBtn.addEventListener("click", function () { li.remove(); });

      li.appendChild(hidden);
      li.appendChild(label);
      li.appendChild(removeBtn);
      itemsEl.appendChild(li);
    }

    if (addBtn) {
      addBtn.addEventListener("click", function () {
        var name = (nameInput.value || "").trim();
        if (!name) { showToast("Digite o nome do arquivo", "error"); return; }
        addItem(name);
        nameInput.value = "";
      });
    }
  });
}

/* ---------- Tabs (equivalente ao Radix Tabs) ---------- */
// Marcação esperada:
// <div data-tabs>
//   <button data-tabs-trigger="valor">...</button>
//   <div data-tabs-content="valor">...</div>
// </div>
function initTabs() {
  document.querySelectorAll("[data-tabs]").forEach(function (root) {
    var triggers = root.querySelectorAll("[data-tabs-trigger]");
    var contents = root.querySelectorAll("[data-tabs-content]");

    function activate(value) {
      triggers.forEach(function (t) {
        var isActive = t.dataset.tabsTrigger === value;
        t.setAttribute("data-state", isActive ? "active" : "inactive");
      });
      contents.forEach(function (c) {
        c.classList.toggle("hidden", c.dataset.tabsContent !== value);
      });
    }

    triggers.forEach(function (trigger) {
      trigger.addEventListener("click", function () {
        activate(trigger.dataset.tabsTrigger);
      });
    });

    // abre a aba indicada no endereço (ex.: /configuracoes/#security)
    var wanted = (window.location.hash || "").slice(1);
    if (wanted && root.querySelector('[data-tabs-trigger="' + wanted + '"]')) {
      activate(wanted);
    }
  });
}

/* ---------- Menu mobile (equivalente ao MobileNav) ---------- */
function initMobileNav() {
  var toggleBtn = document.querySelector("[data-mobile-nav-toggle]");
  var panel = document.querySelector("[data-mobile-nav-panel]");
  var overlay = document.querySelector("[data-mobile-nav-overlay]");
  var iconMenu = document.querySelector("[data-mobile-nav-icon-menu]");
  var iconClose = document.querySelector("[data-mobile-nav-icon-close]");

  if (!toggleBtn || !panel) return;

  function setOpen(open) {
    panel.classList.toggle("hidden", !open);
    if (overlay) overlay.classList.toggle("hidden", !open);
    if (iconMenu) iconMenu.classList.toggle("hidden", open);
    if (iconClose) iconClose.classList.toggle("hidden", !open);
    toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  toggleBtn.addEventListener("click", function () {
    var isOpen = !panel.classList.contains("hidden");
    setOpen(!isOpen);
  });

  if (overlay) {
    overlay.addEventListener("click", function () { setOpen(false); });
  }

  panel.querySelectorAll("a").forEach(function (link) {
    link.addEventListener("click", function () { setOpen(false); });
  });
}

/* ---------- Toast simples (equivalente ao "sonner") ---------- */
function showToast(message, type) {
  var container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "fixed bottom-4 left-4 right-4 sm:left-auto sm:max-w-sm z-[100] flex flex-col gap-2";
    document.body.appendChild(container);
  }

  var toast = document.createElement("div");
  var color = type === "error" ? "bg-destructive text-destructive-foreground" : "bg-primary text-primary-foreground";
  toast.className = "rounded-md px-4 py-3 text-sm shadow-lg " + color;
  toast.textContent = message;
  container.appendChild(toast);

  setTimeout(function () {
    toast.remove();
  }, type === "error" ? 7000 : 5000);
}
