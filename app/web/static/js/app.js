/* ============================================================
   app.js —— 应用骨架：侧栏、顶栏、路由、启动
   ------------------------------------------------------------
   ★ 路由用"哈希"（#/stock、#/orders）：
     # 后面的内容浏览器不会发给服务器，所以刷新任何页面都不会 404，
     服务器也只需要处理 "/" 一个页面。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  /* ---------- 侧栏菜单 ----------
     show() 决定这一项对当前角色是否显示。
     注意它只是"不显示"，真正的权限拦截在后端。 */
  const NAV = [
    { group: '总览', items: [
      { id: 'dashboard', label: '工作台', icon: 'dashboard' },
    ]},
    { group: '业务流转', items: [
      { id: 'stock', label: '库存与流水', icon: 'stock',
        show: () => App.can('stock', 'read') },
      { id: 'orders', label: '订单', icon: 'orders',
        show: () => App.can('sales_order', 'read') || App.can('supply_order', 'read') },
      { id: 'requisitions', label: '缺货需求', icon: 'requisition',
        show: () => App.can('requisition', 'read') },
      { id: 'reversal', label: '逆向单据', icon: 'reversal',
        show: () => App.can('reversal', 'read') },
      { id: 'finance', label: '资金', icon: 'finance',
        show: () => App.can('finance', 'read') },
    ]},
    { group: '基础数据', items: [
      { id: 'catalog', label: '目录与关联', icon: 'catalog',
        show: () => App.can('catalog', 'read') || App.can('credential', 'read') ||
                     App.can('supply_relation', 'read') || App.can('sales_relation', 'read') },
      { id: 'onboarding', label: '开户与归属', icon: 'onboarding',
        show: () => App.can('binding', 'read') || App.can('hospital_account', 'read') },
    ]},
  ];

  /** 当前路由 id */
  function route() {
    const h = location.hash.replace(/^#\/?/, '');
    return h || 'dashboard';
  }

  App.navigate = function (id) { location.hash = '#/' + id; };

  /** 清空容器并塞进新内容 */
  App.fill = function (root, ...nodes) {
    root.innerHTML = '';
    const append = (n) => {
      if (n === null || n === undefined || n === false) return;
      if (Array.isArray(n)) n.forEach(append);
      else root.appendChild(n instanceof Node ? n : document.createTextNode(String(n)));
    };
    nodes.forEach(append);
    return root;
  };

  let titleEl, subEl, contentEl;

  function renderShell() {
    const s = App.state.session;
    const root = document.getElementById('app');
    root.innerHTML = '';

    // 侧栏
    const nav = App.h('div', { class: 'nav' });
    NAV.forEach((g) => {
      const items = g.items.filter((i) => !i.show || i.show());
      if (!items.length) return;
      nav.appendChild(App.h('div', { class: 'nav-group-label' }, g.group));
      items.forEach((i) => {
        nav.appendChild(
          App.h('div', {
            class: 'nav-item' + (i.id === route() ? ' active' : ''),
            onclick: () => App.navigate(i.id),
          }, App.ic(i.icon), App.h('span', {}, i.label))
        );
      });
    });

    const sidebar = App.h('div', { class: 'sidebar' },
      App.h('div', { class: 'brand' },
        App.h('div', { class: 'brand-mark', html: App.icon.box }),
        App.h('div', {},
          App.h('div', { class: 'brand-name' }, 'IVD 供应链'),
          App.h('div', { class: 'brand-sub' }, '参考实现')
        )
      ),
      nav,
      App.h('div', { class: 'sidebar-foot' },
        '库存单一来源 · 货钱分离 · 逆向可追溯',
        App.h('br'), 'FastAPI + PostgreSQL'
      )
    );

    // 顶栏
    titleEl = App.h('div', { class: 'page-title' }, '');
    subEl = App.h('div', { class: 'page-sub' }, '');
    contentEl = App.h('div', { class: 'content' });

    const orgName = App.orgName(s.org_id);
    const initial = (s.username || 'U').slice(0, 1).toUpperCase();

    const topbar = App.h('div', { class: 'topbar' },
      App.h('div', {}, titleEl, subEl),
      App.h('div', { class: 'topbar-right' },
        App.h('div', { class: 'user-chip' },
          App.h('div', { class: 'avatar' }, initial),
          App.h('div', {},
            App.h('div', { class: 'user-name' }, s.username || '用户'),
            App.h('div', { class: 'user-org' }, App.label('role', s.role) + ' · ' + orgName)
          )
        ),
        App.h('button', {
          class: 'btn ghost sm',
          onclick: logout,
        }, App.ic('logout'), '退出')
      )
    );

    root.appendChild(
      App.h('div', { class: 'app-shell' }, sidebar, App.h('div', { class: 'main' }, topbar, contentEl))
    );
  }

  function logout() {
    App.clearSession();
    App.state.session = null;
    App.showLogin();
  }

  async function renderPage() {
    const id = route();
    const page = App.pages[id] || App.pages.dashboard;
    titleEl.textContent = page.title || '';
    subEl.textContent = page.sub || '';
    App.fill(contentEl, App.loading());

    try {
      await page.render(contentEl);
    } catch (e) {
      App.fill(contentEl,
        App.card({
          title: '页面加载失败',
          body: App.banner('', e.message || String(e), 'warn'),
        })
      );
    }
  }

  /* ---------- 启动 ----------
     顺序：读本地登录态 → 没有就显示登录页；
     有就找后端确认令牌还有效（/auth/me），再拉对照表，最后渲染页面。 */
  App.boot = async function () {
    const s = App.loadSession();
    if (!s || !s.token) return App.showLogin();

    App.state.session = s;
    try {
      const me = await App.get('/auth/me');
      s.user_id = me.user_id;
      s.role = me.role;
      s.org_id = me.org_id;
      App.saveSession(s);
      await App.loadRefs();
      renderShell();
      await renderPage();
    } catch (e) {
      App.clearSession();
      App.state.session = null;
      App.showLogin();
    }
  };

  App.showLogin = function () {
    const root = document.getElementById('app');
    root.innerHTML = '';
    App.renderLogin(root);
  };

  // 路由变化 → 重新渲染（重新渲染整壳是为了让侧栏高亮跟着变）
  window.addEventListener('hashchange', function () {
    if (App.state.session) {
      renderShell();
      renderPage();
    }
  });

  document.addEventListener('DOMContentLoaded', App.boot);
})();
