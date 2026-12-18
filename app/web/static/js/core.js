/* ============================================================
   core.js —— 前端内核
   ------------------------------------------------------------
   所有页面共用这一份：发请求、存登录态、格式化数字、弹窗、表格。
   页面文件只负责"拿数据 + 拼组件"，不自己写 fetch、不自己写弹窗。

   ★ 为什么不用 Vue / React？
   这个项目的前端复杂度还没到需要框架的程度。原生 JS + 一套小组件，
   你能看清每一行在干什么——对学习更友好，也不引入构建工具。
   ============================================================ */

(function () {
  'use strict';

  const App = (window.App = {
    pages: {},                                   // 页面注册表：id → { title, sub, render }
    state: { session: null },                    // 登录态
    refs: { orgs: [], skus: [], warehouses: [] }, // 常用对照表（id → 名称）
  });

  /* ---------- 图标：内联 SVG，不依赖任何外部字体或图片 ---------- */
  const svg = (d) =>
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'stroke-linecap="round" stroke-linejoin="round">' + d + '</svg>';

  App.icon = {
    dashboard: svg('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
    stock: svg('<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>'),
    orders: svg('<path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6M9 16h4"/>'),
    catalog: svg('<path d="M4 7V5a1 1 0 0 1 1-1h3"/><path d="M20 7V5a1 1 0 0 0-1-1h-3"/><path d="M4 17v2a1 1 0 0 0 1 1h3"/><path d="M20 17v2a1 1 0 0 1-1 1h-3"/><rect x="8" y="8" width="8" height="8" rx="1.5"/>'),
    onboarding: svg('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>'),
    requisition: svg('<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/><path d="M12 9v4M12 17h.01"/>'),
    reversal: svg('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>'),
    finance: svg('<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M2 10h20"/><path d="M6 15h4"/>'),
    plus: svg('<path d="M12 5v14M5 12h14"/>'),
    check: svg('<path d="M20 6 9 17l-5-5"/>'),
    x: svg('<path d="M18 6 6 18M6 6l12 12"/>'),
    alert: svg('<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>'),
    info: svg('<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>'),
    refresh: svg('<path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/>'),
    logout: svg('<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>'),
    box: svg('<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/>'),
    shield: svg('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>'),
    ledger: svg('<path d="M4 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4z"/><path d="M8 8h8M8 12h8M8 16h5"/>'),
    user: svg('<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>'),
  };

  /* ---------- h()：用代码造 DOM 元素 ----------
     h('div', {class:'card'}, '文字', h('span', null, '子元素'))
     比拼字符串再 innerHTML 安全——用户输入的内容不会被当成 HTML 执行。 */
  App.h = function (tag, props, ...children) {
    const el = document.createElement(tag);
    if (props) {
      for (const key in props) {
        const v = props[key];
        if (v === null || v === undefined || v === false) continue;
        if (key === 'class') el.className = v;
        else if (key === 'html') el.innerHTML = v;
        else if (key === 'text') el.textContent = v;
        else if (key === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (key.startsWith('on') && typeof v === 'function')
          el.addEventListener(key.slice(2).toLowerCase(), v);
        else if (v === true) el.setAttribute(key, '');
        else el.setAttribute(key, v);
      }
    }
    const append = (c) => {
      if (c === null || c === undefined || c === false) return;
      if (Array.isArray(c)) c.forEach(append);
      else if (c instanceof Node) el.appendChild(c);
      else el.appendChild(document.createTextNode(String(c)));
    };
    children.forEach(append);
    return el;
  };

  /** 造一个图标节点 */
  App.ic = (name) => App.h('span', { html: App.icon[name] || '', style: { display: 'inline-flex' } });

  /* ============================================================
     登录态
     存在 localStorage 里：关掉标签页再打开，登录还在。
     注意：localStorage 里的东西任何脚本都能读，所以只存令牌，不存密码。
     ============================================================ */
  const SKEY = 'ivdref.session';

  App.loadSession = function () {
    try { return JSON.parse(localStorage.getItem(SKEY)); } catch (e) { return null; }
  };
  App.saveSession = function (s) { localStorage.setItem(SKEY, JSON.stringify(s)); };
  App.clearSession = function () { localStorage.removeItem(SKEY); };

  /* ============================================================
     发请求
     ★ 统一处理三件事：自动带令牌、把错误翻译成人话、401 自动登出。
     ============================================================ */
  function errText(data, status) {
    if (!data) return '请求失败（HTTP ' + status + '）';
    const d = data.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) {
      // FastAPI 的 422 校验错误长这样：[{loc:[...], msg:'...'}]
      return d.map((e) => {
        const field = Array.isArray(e.loc) ? e.loc[e.loc.length - 1] : '';
        return (field ? field + '：' : '') + (e.msg || '').replace(/^Value error, /, '');
      }).join('；');
    }
    return '请求失败（HTTP ' + status + '）';
  }

  async function request(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const s = App.state.session;
    if (s && s.token) headers.Authorization = 'Bearer ' + s.token;

    const res = await fetch(path, {
      method: method,
      headers: headers,
      body: body === undefined ? null : JSON.stringify(body),
    });

    const text = await res.text();
    let data = null;
    if (text) { try { data = JSON.parse(text); } catch (e) { data = { detail: text }; } }

    if (!res.ok) {
      // 401 = 令牌失效或没登录：清掉本地登录态，回到登录页
      if (res.status === 401 && s) {
        App.clearSession();
        App.state.session = null;
        if (App.showLogin) App.showLogin();
      }
      const err = new Error(errText(data, res.status));
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  App.get = (p) => request('GET', p);
  App.post = (p, b) => request('POST', p, b === undefined ? {} : b);
  App.patch = (p, b) => request('PATCH', p, b);

  /** 把对象拼成查询串，自动跳过空值：qs({page:1, keyword:''}) → '?page=1' */
  App.qs = function (obj) {
    const p = new URLSearchParams();
    for (const k in obj) {
      const v = obj[k];
      if (v !== '' && v !== null && v !== undefined && v !== false) p.append(k, v);
    }
    const s = p.toString();
    return s ? '?' + s : '';
  };

  /* ============================================================
     格式化
     后端金额/数量都是字符串（Decimal 转的），前端只负责"显示得好看"。
     ============================================================ */
  App.num = function (v) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    if (Number.isNaN(n)) return String(v);
    return Number.isInteger(n) ? String(n) : String(parseFloat(n.toFixed(4)));
  };

  App.money = function (v) {
    const n = Number(v || 0);
    if (Number.isNaN(n)) return String(v);
    return '¥' + n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };

  App.date = (v) => (v ? String(v).slice(0, 10) : '—');

  App.dt = function (v) {
    if (!v) return '—';
    const d = new Date(v);
    if (isNaN(d.getTime())) return String(v);
    const p = (n) => String(n).padStart(2, '0');
    return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
  };

  /* ============================================================
     状态词典：把后端的状态码翻译成中文 + 颜色
     集中放在这里，页面里就不需要到处写 if (status === 'paid')。
     ============================================================ */
  App.status = {
    fulfillment: {
      draft: ['草稿', 'muted'], confirmed: ['已确认', 'info'],
      partially_shipped: ['部分发货', 'warn'], shipped: ['已发货', 'ok'], cancelled: ['已取消', 'muted'],
    },
    payment: {
      unpaid: ['未收款', 'bad'], partially_paid: ['部分收款', 'warn'], paid: ['已收款', 'ok'],
    },
    audit: { pending: ['待审核', 'warn'], approved: ['已通过', 'ok'], rejected: ['已驳回', 'bad'] },
    binding: { pending: ['待审核', 'warn'], approved: ['已生效', 'ok'], rejected: ['已拒绝', 'bad'] },
    requisition: { open: ['待处理', 'warn'], converted: ['已转采购', 'ok'], closed: ['已关闭', 'muted'] },
    reversal: { pending: ['待审批', 'warn'], approved: ['已生效', 'ok'], rejected: ['已驳回', 'bad'] },
    expiry: {
      valid: ['有效', 'ok'], expiring_soon: ['临期', 'warn'], expired: ['已过期', 'bad'], permanent: ['长期有效', 'info'],
    },
    movement: {
      receive: ['采购入库', 'ok'], ship: ['销售发货', 'info'],
      reverse_receive: ['冲销入库', 'bad'], reverse_ship: ['退货入库', 'ok'],
      adjust_gain: ['盘点盘盈', 'info'], adjust_loss: ['盘点盘亏', 'warn'],
    },
    org_type: {
      vendor: ['厂商', 'info'], spd: ['SPD', 'ok'], hospital: ['医院', 'warn'], merchant: ['商家', 'muted'],
    },
    role: {
      vendor: '厂商', spd_operator: 'SPD 操作员', spd_admin: 'SPD 管理员', hospital: '医院', merchant: '商家',
    },
    sku_type: { instrument: '仪器', reagent: '试剂' },
    invoice_type: {
      special_vat: '增值税专用发票', normal_vat: '增值税普通发票',
      electronic: '电子发票', none: '不开票',
    },
    reversal_type: {
      purchase_return: '采购退货', wrong_receive: '错误入库冲销', sales_return: '销售退货',
      wrong_ship: '错误发货冲销', stocktake_gain: '盘点盘盈', stocktake_loss: '盘点盘亏',
    },
    direction: { inbound: '回款', outbound: '付款' },
  };

  /** 状态标签。kind 是词典名，value 是后端给的状态码
   *
   * ★ 词典项有两种写法：['已通过', 'ok']（带颜色）或 '采购退货'（纯文字）。
   *   两种都支持——纯文字的按"中性色"渲染。
   *   （早期只有数组写法，纯文字的项会被取成首字符，
   *    界面上就会显示成"采""回""试"这种单字，很坑。）
   */
  App.pill = function (kind, value) {
    const dict = App.status[kind] || {};
    const item = dict[value];
    const isArr = Array.isArray(item);
    const label = item ? (isArr ? item[0] : item) : (value || '—');
    const tone = item ? (isArr ? item[1] : 'muted') : 'muted';
    return App.h('span', { class: 'pill pill-' + tone }, label);
  };

  App.label = (kind, value) => {
    const item = (App.status[kind] || {})[value];
    if (!item) return value || '—';
    return Array.isArray(item) ? item[0] : item;
  };

  /* ============================================================
     对照表：id → 名称
     后端只给 id，页面要显示名字，所以启动时把常用列表拉一次存起来。
     ★ 注意按权限判断：没有仓库读权限的角色去拉仓库会吃 403，
       所以只有能读的角色才拉，其余给空数组。
     ============================================================ */
  App.loadRefs = async function () {
    const safe = (p) => App.get(p).then((r) => r.items || r).catch(() => []);
    const none = Promise.resolve([]);
    const [orgs, skus, whs] = await Promise.all([
      safe('/api/orgs'),
      safe('/api/sku-directory'),
      App.can('warehouse', 'read') ? safe('/api/warehouses?size=100') : none,
    ]);
    App.refs.orgs = orgs;
    App.refs.skus = skus;
    App.refs.warehouses = whs;
  };

  App.orgName = function (id) {
    const o = App.refs.orgs.find((x) => x.id === id);
    return o ? o.name : '组织 #' + id;
  };
  App.skuName = function (id) {
    const s = App.refs.skus.find((x) => x.id === id);
    return s ? s.name : '商品 #' + id;
  };
  App.skuCode = function (id) {
    const s = App.refs.skus.find((x) => x.id === id);
    return s ? s.code : '—';
  };
  App.whName = function (id) {
    const w = App.refs.warehouses.find((x) => x.id === id);
    return w ? w.name : '仓库 #' + id;
  };

  /* ============================================================
     权限镜像
     ★ 这张表**只用于"不显示你做不到的按钮"**，不是安全边界。
     真正的拦截在后端每个接口里（assert_can）。
     前端藏按钮只是让人少点几次没用的操作——就算有人改了前端，
     后端照样返回 403。
     ============================================================ */
  const PERM = {
    vendor: {
      catalog: ['read', 'create', 'update', 'delete'],
      qualification: ['read', 'create', 'update'],
      credential: ['read'],
      supply_relation: ['read', 'create', 'update', 'delete'],
      sales_relation: ['read'],
      invoice_profile: ['read'],
    },
    spd_operator: {
      catalog: ['read'], qualification: ['read'], credential: ['read'],
      supply_relation: ['read'],
      supply_order: ['read', 'place_order', 'receive', 'delete'],
      sales_relation: ['read'],
      sales_order: ['read', 'place_order', 'ship', 'delete'],
      stock: ['read'], reversal: ['read', 'create'], warehouse: ['read'],
      requisition: ['read', 'update'],
      invoice_profile: ['read'],
    },
    spd_admin: {
      catalog: ['read'],
      qualification: ['read', 'approve', 'delete'],
      credential: ['read', 'approve'],
      supply_relation: ['read', 'update', 'delete'],
      supply_order: ['read'],
      sales_relation: ['read', 'create', 'update', 'delete'],
      sales_order: ['read', 'ship'],
      stock: ['read'],
      finance: ['read', 'settle'],
      reversal: ['read', 'approve'],
      binding: ['read', 'approve'],
      merchant_account: ['read', 'create'],
      hospital_account: ['read', 'create'],
      warehouse: ['read', 'create'],
      requisition: ['read'],
      invoice_profile: ['read', 'create', 'update', 'delete'],
    },
    hospital: {
      catalog: ['read'], qualification: ['read'], credential: ['read'],
      sales_relation: ['read'],
      sales_order: ['read', 'place_order', 'delete'],
      finance: ['read'],
      binding: ['read', 'create'],
      requisition: ['read', 'create'],
      invoice_profile: ['read'],
    },
    merchant: {
      credential: ['read', 'create', 'update'],
      supply_relation: ['read'],
      supply_order: ['read'],
      invoice_profile: ['read'],
    },
  };

  App.can = function (resource, action) {
    const s = App.state.session;
    if (!s) return false;
    const m = PERM[s.role] || {};
    return (m[resource] || []).includes(action);
  };

  App.role = () => (App.state.session ? App.state.session.role : '');

  /* ============================================================
     提示气泡
     ============================================================ */
  App.toast = function (title, tone, desc) {
    const node = App.h(
      'div',
      { class: 'toast ' + (tone || 'ok') },
      App.ic(tone === 'bad' ? 'alert' : tone === 'warn' ? 'info' : 'check'),
      App.h('div', {},
        App.h('div', { class: 't-title' }, title),
        desc ? App.h('div', { class: 't-desc' }, desc) : null
      )
    );
    document.getElementById('toast-root').appendChild(node);
    setTimeout(() => {
      node.style.transition = 'opacity .25s';
      node.style.opacity = '0';
      setTimeout(() => node.remove(), 260);
    }, 3200);
  };

  /* ============================================================
     弹窗 / 抽屉 / 确认框
     ============================================================ */
  App.modal = function (opts) {
    const backdrop = App.h('div', { class: 'backdrop' });
    const close = () => { backdrop.remove(); if (opts.onClose) opts.onClose(); };

    const panel = App.h(
      'div',
      { class: 'modal', style: opts.width ? { maxWidth: opts.width } : null },
      App.h('div', { class: 'modal-head' },
        App.h('div', {},
          App.h('div', { class: 'modal-title' }, opts.title),
          opts.desc ? App.h('div', { class: 'modal-desc' }, opts.desc) : null
        ),
        App.h('button', { class: 'icon-btn', html: App.icon.x, onclick: close })
      ),
      App.h('div', { class: 'modal-body' }, opts.body),
      opts.footer ? App.h('div', { class: 'modal-foot' }, opts.footer) : null
    );

    backdrop.appendChild(panel);
    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });
    document.getElementById('modal-root').appendChild(backdrop);
    return { close: close, panel: panel };
  };

  /**
   * 表单弹窗。fields: [{name,label,type,required,placeholder,options,value,hint}]
   * 返回 Promise：提交成功 → resolve(结果)，取消 → resolve(null)。
   * 失败时把后端返回的错误显示在弹窗里，不关窗——用户能改了再提交。
   *
   * opts.live(values) 选填：每次输入变化都会调用，返回一段提示文字。
   * 用来做"填倍数 → 实时显示算出来的售价"这种联动。
   */
  App.formModal = function (opts) {
    return new Promise((resolve) => {
      const fields = opts.fields || [];
      const errBox = App.h('div', { class: 'form-error', style: { display: 'none' } });
      const liveBox = App.h('div', {
        style: { display: 'none', marginTop: '6px', fontSize: '13px', color: 'var(--brand)' },
      });
      const body = App.h('div', {}, errBox);
      const inputs = {};

      fields.forEach((f) => {
        const wrap = App.h('div', { class: 'field' });
        wrap.appendChild(
          App.h('label', {}, f.label, f.required ? App.h('span', { class: 'req' }, '*') : null)
        );

        let input;
        if (f.type === 'select') {
          input = App.h('select', { class: 'select' });
          (f.options || []).forEach((o) =>
            input.appendChild(App.h('option', { value: o.value }, o.label))
          );
          if (f.value !== undefined && f.value !== null) input.value = String(f.value);
        } else if (f.type === 'textarea') {
          input = App.h('textarea', { class: 'textarea', placeholder: f.placeholder || '' });
          input.value = f.value || '';
        } else {
          input = App.h('input', {
            class: 'input',
            type: f.type || 'text',
            placeholder: f.placeholder || '',
            step: f.step || null,
          });
          if (f.value !== undefined && f.value !== null) input.value = f.value;
        }
        if (f.disabled) input.disabled = true;

        inputs[f.name] = { el: input, def: f };
        wrap.appendChild(input);
        if (f.hint) wrap.appendChild(App.h('div', { class: 'hint' }, f.hint));
        body.appendChild(wrap);
      });

      body.appendChild(liveBox);

      const collect = () => {
        const values = {};
        for (const name in inputs) {
          const { el, def } = inputs[name];
          let v = el.value;
          if (def.type === 'number') v = v === '' ? '' : Number(v);
          values[name] = v;
        }
        return values;
      };

      const refreshLive = () => {
        if (!opts.live) return;
        const text = opts.live(collect()) || '';
        liveBox.textContent = text;
        liveBox.style.display = text ? 'block' : 'none';
      };

      Object.values(inputs).forEach(({ el }) => {
        el.addEventListener('input', refreshLive);
        el.addEventListener('change', refreshLive);
      });
      refreshLive();

      const submitBtn = App.h('button', { class: 'btn primary' }, opts.submitText || '提交');
      const cancelBtn = App.h('button', { class: 'btn ghost' }, '取消');

      const m = App.modal({
        title: opts.title,
        desc: opts.desc,
        body: body,
        width: opts.width,
        footer: [cancelBtn, submitBtn],
      });

      cancelBtn.addEventListener('click', () => { m.close(); resolve(null); });

      submitBtn.addEventListener('click', async () => {
        const values = collect();
        for (const name in inputs) {
          const { def } = inputs[name];
          const v = values[name];
          if (def.required && (v === '' || v === null || v === undefined)) {
            errBox.textContent = '请填写：' + def.label;
            errBox.style.display = 'block';
            return;
          }
        }
        errBox.style.display = 'none';
        submitBtn.disabled = true;
        submitBtn.textContent = '处理中…';
        try {
          const result = await opts.onSubmit(values);
          m.close();
          resolve(result === undefined ? true : result);
        } catch (e) {
          errBox.textContent = e.message || '操作失败';
          errBox.style.display = 'block';
          submitBtn.disabled = false;
          submitBtn.textContent = opts.submitText || '提交';
        }
      });
    });
  };

  App.confirm = function (opts) {
    return new Promise((resolve) => {
      const okBtn = App.h(
        'button',
        { class: 'btn ' + (opts.tone === 'danger' ? 'danger' : 'primary') },
        opts.confirmText || '确认'
      );
      const cancelBtn = App.h('button', { class: 'btn ghost' }, '取消');
      const m = App.modal({
        title: opts.title || '请确认',
        body: App.h('div', { class: 'small muted' }, opts.message || ''),
        width: 430,
        footer: [cancelBtn, okBtn],
      });
      cancelBtn.addEventListener('click', () => { m.close(); resolve(false); });
      okBtn.addEventListener('click', () => { m.close(); resolve(true); });
    });
  };

  App.drawer = function (opts) {
    const backdrop = App.h('div', { class: 'drawer-backdrop' });
    const close = () => backdrop.remove();
    const bodyEl = App.h('div', { class: 'drawer-body' }, opts.body);

    backdrop.appendChild(
      App.h('div', { class: 'drawer' },
        App.h('div', { class: 'modal-head' },
          App.h('div', {},
            App.h('div', { class: 'modal-title' }, opts.title),
            opts.desc ? App.h('div', { class: 'modal-desc' }, opts.desc) : null
          ),
          App.h('button', { class: 'icon-btn', html: App.icon.x, onclick: close })
        ),
        bodyEl,
        opts.footer ? App.h('div', { class: 'modal-foot' }, opts.footer) : null
      )
    );

    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });
    document.getElementById('modal-root').appendChild(backdrop);
    return { close: close, body: bodyEl };
  };

  /* ============================================================
     展示组件
     ============================================================ */
  App.card = function (o) {
    return App.h('div', { class: 'card' },
      o.title
        ? App.h('div', { class: 'card-head' },
            App.h('div', {},
              App.h('div', { class: 'card-title' }, o.title),
              o.desc ? App.h('div', { class: 'card-desc' }, o.desc) : null
            ),
            o.actions || null
          )
        : null,
      App.h('div', { class: 'card-body' + (o.tight ? ' tight' : '') }, o.body)
    );
  };

  App.banner = function (title, text, tone) {
    return App.h('div', { class: 'banner ' + (tone || '') },
      App.ic(tone === 'warn' ? 'alert' : 'info'),
      App.h('div', {},
        title ? App.h('div', { class: 'b-title' }, title) : null,
        text
      )
    );
  };

  App.empty = function (title, desc) {
    return App.h('div', { class: 'empty' },
      App.h('div', { html: App.icon.box }),
      App.h('div', { class: 'e-title' }, title || '暂无数据'),
      desc ? App.h('div', { class: 'e-desc' }, desc) : null
    );
  };

  App.loading = function () {
    return App.h('div', { class: 'loading-row' },
      [86, 64, 92, 70].map((w) => App.h('div', { class: 'skeleton', style: { width: w + '%' } }))
    );
  };

  App.sectionTitle = (text) => App.h('div', { class: 'section-title' }, text);

  /**
   * 表格。columns: [{title, key, align, width, render(row)}]
   * render 返回节点或字符串；不写 render 就直接取 row[key]。
   */
  App.table = function (o) {
    if (!o.rows || !o.rows.length) return App.empty(o.empty || '暂无数据', o.emptyDesc);
    const cols = o.columns;

    const thead = App.h('thead', {},
      App.h('tr', {},
        cols.map((c) =>
          App.h('th', {
            class: c.align === 'right' ? 'right' : null,
            style: c.width ? { width: c.width } : null,
          }, c.title)
        )
      )
    );

    const tbody = App.h('tbody', {},
      o.rows.map((row, i) => {
        const tr = App.h('tr', { class: o.onRow ? 'clickable' : null },
          cols.map((c) => {
            const v = c.render ? c.render(row, i) : row[c.key];
            return App.h('td', { class: c.align === 'right' ? 'right' : null },
              v === null || v === undefined || v === '' ? '—' : v
            );
          })
        );
        if (o.onRow) tr.addEventListener('click', () => o.onRow(row));
        return tr;
      })
    );

    return App.h('div', { class: 'table-wrap' }, App.h('table', { class: 'table' }, thead, tbody));
  };

  /** 分页条。总数不超过一页就不显示。 */
  App.pager = function (o) {
    const pages = Math.ceil((o.total || 0) / (o.size || 20));
    if (pages <= 1) return null;
    const btn = (label, page, disabled) =>
      App.h('button', {
        class: 'btn ghost sm',
        disabled: disabled,
        onclick: () => o.onPage(page),
      }, label);

    return App.h('div', { class: 'row', style: { padding: '12px 20px', borderTop: '1px solid var(--line-2)' } },
      App.h('span', { class: 'small muted' }, '共 ' + o.total + ' 条 · 第 ' + o.page + ' / ' + pages + ' 页'),
      App.h('span', { class: 'spacer' }),
      btn('上一页', o.page - 1, o.page <= 1),
      btn('下一页', o.page + 1, o.page >= pages)
    );
  };

  /** 标签页 */
  App.tabs = function (o) {
    return App.h('div', { class: 'tabs' },
      o.items.map((t) =>
        App.h('div', {
          class: 'tab' + (t.id === o.active ? ' active' : ''),
          onclick: () => o.onChange(t.id),
        }, t.label)
      )
    );
  };

  /** 按钮 */
  App.btn = function (label, opts) {
    const o = opts || {};
    return App.h('button', {
      class: 'btn ' + (o.cls || 'ghost') + (o.sm ? ' sm' : ''),
      disabled: o.disabled,
      onclick: o.onClick,
    }, o.icon ? App.ic(o.icon) : null, label);
  };

  /**
   * 统一的"执行一个动作"包装：自动禁用按钮、失败弹提示、成功弹提示。
   * 页面里所有会改数据的按钮都走这里，错误处理就不用各写一遍。
   */
  App.act = async function (btn, fn, okMsg) {
    const old = btn.textContent;
    btn.disabled = true;
    try {
      const r = await fn();
      if (okMsg) App.toast(okMsg, 'ok');
      return r;
    } catch (e) {
      App.toast(e.message || '操作失败', 'bad');
      throw e;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  };

  /** 把"下拉选项"从对照表里造出来 */
  App.options = function (items, labelFn, valueFn) {
    return (items || []).map((it) => ({
      value: valueFn ? valueFn(it) : it.id,
      label: labelFn ? labelFn(it) : it.name,
    }));
  };
})();
