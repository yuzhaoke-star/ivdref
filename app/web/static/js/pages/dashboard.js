/* ============================================================
   dashboard.js —— 工作台
   ------------------------------------------------------------
   思路：先并行把"当前角色看得见的几类数据"各拉一页，
   然后拼成 KPI 卡 + 待办 + 最近订单。
   拉不到的（比如商家没有订单权限）就跳过，不报错。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  App.pages.dashboard = {
    title: '工作台',
    sub: '当前身份能做什么、现在有多少待办',

    render: async function (root) {
      const safe = (p) => App.get(p).catch(() => ({ items: [], total: 0 }));
      const q = [];

      let sales = null, supply = null, reqs = null, binds = null, quals = null, creds = null;

      if (App.can('sales_order', 'read')) q.push(safe('/api/sales-orders?size=100').then((r) => (sales = r)));
      if (App.can('supply_order', 'read')) q.push(safe('/api/supply-orders?size=100').then((r) => (supply = r)));
      if (App.can('requisition', 'read')) q.push(safe('/api/requisitions?size=100').then((r) => (reqs = r)));
      if (App.can('binding', 'read')) q.push(safe('/api/bindings?size=100').then((r) => (binds = r)));
      if (App.can('qualification', 'read')) q.push(safe('/api/qualifications?size=100').then((r) => (quals = r)));
      if (App.can('credential', 'read')) q.push(safe('/api/credentials?size=100').then((r) => (creds = r)));

      await Promise.all(q);

      const count = (page, fn) => (page ? page.items.filter(fn).length : 0);

      /* ---------- KPI ---------- */
      const kpis = [];

      if (sales) {
        const pending = count(sales, (o) => o.fulfillment_status === 'confirmed' || o.fulfillment_status === 'partially_shipped');
        kpis.push(kpi('销售订单', sales.total, pending ? '待发货 ' + pending + ' 单' : '全部已发完', pending ? 'warn' : ''));
      }
      if (supply) {
        const pending = count(supply, (o) => o.fulfillment_status === 'confirmed' || o.fulfillment_status === 'partially_shipped');
        kpis.push(kpi('采购订单', supply.total, pending ? '待入库 ' + pending + ' 单' : '全部已入库', pending ? 'warn' : ''));
      }
      if (reqs) {
        const open = count(reqs, (r) => r.status === 'open');
        kpis.push(kpi('缺货需求单', reqs.total, open ? open + ' 条待处理' : '没有待处理需求', open ? 'warn' : ''));
      }

      const pendingAudit =
        count(binds, (b) => b.status === 'pending') +
        count(quals, (x) => x.audit_status === 'pending') +
        count(creds, (x) => x.audit_status === 'pending');
      if (binds || quals || creds) {
        // 有审核权的角色才叫"待我审核"，否则只是"有待审事项"（由别人处理）
        const mine = App.can('binding', 'approve') || App.can('qualification', 'approve') ||
                     App.can('credential', 'approve');
        kpis.push(kpi(
          mine ? '待我审核' : '待审核事项',
          pendingAudit,
          pendingAudit ? '归属 / 资质 / 凭证' : (mine ? '没有待审事项' : '由 SPD 管理员处理'),
          pendingAudit ? 'info' : ''
        ));
      }

      /* ---------- 待办 ---------- */
      const todos = [];
      if (binds && App.can('binding', 'approve')) {
        const n = count(binds, (b) => b.status === 'pending');
        if (n) todos.push(todo('有 ' + n + ' 条医院归属申请待审核', '去审核', 'onboarding'));
      }
      if (quals && App.can('qualification', 'approve')) {
        const n = count(quals, (x) => x.audit_status === 'pending');
        if (n) todos.push(todo('有 ' + n + ' 份资质文件待审核', '去审核', 'catalog'));
      }
      if (reqs && App.can('requisition', 'update')) {
        const n = count(reqs, (r) => r.status === 'open');
        if (n) todos.push(todo('有 ' + n + ' 条缺货需求待转采购', '去处理', 'requisitions'));
      }
      if (sales && App.can('sales_order', 'ship')) {
        const n = count(sales, (o) => o.fulfillment_status === 'confirmed' || o.fulfillment_status === 'partially_shipped');
        if (n) todos.push(todo('有 ' + n + ' 张销售订单待发货', '去发货', 'orders'));
      }
      if (supply && App.can('supply_order', 'receive')) {
        const n = count(supply, (o) => o.fulfillment_status === 'confirmed' || o.fulfillment_status === 'partially_shipped');
        if (n) todos.push(todo('有 ' + n + ' 张采购订单待入库', '去入库', 'orders'));
      }

      /* ---------- 最近订单 ---------- */
      let recent = null;
      if (sales && sales.items.length) {
        recent = {
          title: '最近销售订单',
          rows: sales.items.slice(0, 6),
          cols: [
            { title: '订单号', render: (r) => App.h('span', { class: 'mono' }, r.order_no) },
            { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
            { title: '履约', render: (r) => App.pill('fulfillment', r.fulfillment_status) },
            { title: '资金', render: (r) => App.pill('payment', r.payment_status) },
            { title: '金额', align: 'right', render: (r) => App.money(r.total_amount) },
          ],
        };
      } else if (supply && supply.items.length) {
        recent = {
          title: '最近采购订单',
          rows: supply.items.slice(0, 6),
          cols: [
            { title: '订单号', render: (r) => App.h('span', { class: 'mono' }, r.order_no) },
            { title: '商家', render: (r) => App.orgName(r.merchant_org_id) },
            { title: '履约', render: (r) => App.pill('fulfillment', r.fulfillment_status) },
            { title: '金额', align: 'right', render: (r) => App.money(r.total_amount) },
          ],
        };
      }

      /* ---------- 拼页面 ---------- */
      const parts = [];

      parts.push(App.banner(
        '你现在的身份：' + App.label('role', App.role()) + '（' + App.orgName(App.state.session.org_id) + '）',
        '这个页面只展示你有权限看到的数据。切换账号登录会看到完全不同的内容——' +
        '菜单和按钮是按权限矩阵渲染的，真正的拦截在后端每个接口里。'
      ));

      if (kpis.length) {
        parts.push(App.h('div', { class: 'grid cols-4 mt-18' }, kpis));
      }

      parts.push(App.h('div', { class: 'grid cols-2 mt-18' },
        App.card({
          title: '待办事项',
          desc: '需要你动手处理的事',
          tight: true,
          body: todos.length
            ? App.h('div', {}, todos.map((t) =>
                App.h('div', {
                  style: {
                    display: 'flex', alignItems: 'center', gap: '12px',
                    padding: '14px 20px', borderBottom: '1px solid var(--line-2)',
                  },
                },
                  App.h('span', { class: 'pill pill-warn' }, '待处理'),
                  App.h('span', { class: 'cell-strong' }, t.text),
                  App.h('span', { class: 'spacer' }),
                  App.btn(t.action, { cls: 'soft', sm: true, onClick: () => App.navigate(t.page) })
                )
              ))
            : App.empty('没有待办', '当前身份下所有事项都已处理完'),
        }),
        App.card({
          title: '这套系统改掉了什么',
          desc: '每个缺陷都从架构层面根治，而不是打补丁',
          body: App.h('div', { class: 'grid', style: { gap: '12px' } }, [
            design('Q3', '库存口径单一来源', '库存数字不存在任何表字段里，永远由流水累加得出；全项目只有一个计算函数。'),
            design('Q4', '货和钱彻底分离', '履约状态和资金状态是两条独立的轴，只有财务登记回款才能改变资金状态。'),
            design('Q8', '逆向流程一等公民', '退货、冲销、盘点都是正式单据，要审批、要关联原单、要写原因；库存只被反向流水抵消。'),
            design('Q2', '交易主体锁定', '订单由哪个 SPD 供货在下单时定死，不会因为"谁有货"被自动更换。'),
          ]),
        })
      ));

      if (recent) {
        parts.push(App.h('div', { class: 'mt-18' },
          App.card({
            title: recent.title,
            desc: '点击左侧菜单"订单"可以查看详情并操作',
            tight: true,
            body: App.table({ columns: recent.cols, rows: recent.rows }),
          })
        ));
      }

      App.fill(root, parts);
    },
  };

  function kpi(label, value, hint, tone) {
    return App.h('div', { class: 'kpi ' + (tone || '') },
      App.h('div', { class: 'kpi-label' }, label),
      App.h('div', { class: 'kpi-value' }, String(value)),
      App.h('div', { class: 'kpi-hint' }, hint)
    );
  }

  function todo(text, action, page) {
    return { text: text, action: action, page: page };
  }

  function design(code, title, desc) {
    return App.h('div', { style: { display: 'flex', gap: '12px' } },
      App.h('span', { class: 'tag-code', style: { flex: '0 0 auto', height: 'fit-content' } }, code),
      App.h('div', {},
        App.h('div', { class: 'cell-strong' }, title),
        App.h('div', { class: 'small muted' }, desc)
      )
    );
  }
})();
