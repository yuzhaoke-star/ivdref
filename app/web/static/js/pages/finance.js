/* ============================================================
   finance.js —— 资金
   ------------------------------------------------------------
   对应原系统 Q4 缺陷：发货时把"发完货"直接写成"已收款"。
   这里收款是独立动作：只有财务登记实际到账，资金状态才会变。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  App.pages.finance = {
    title: '资金',
    sub: '收款是独立动作——发货不会让订单变成"已收款"',

    render: async function (root) {
      const canSettle = App.can('finance', 'settle');
      const ordersBox = App.h('div', {});
      const payBox = App.h('div', {});

      async function load() {
        App.fill(ordersBox, App.loading());
        App.fill(payBox, App.loading());
        try {
          const [sales, payments] = await Promise.all([
            App.get('/api/sales-orders?size=100'),
            App.get('/api/payments' + App.qs({ ref_type: 'sales_order', size: 100 })),
          ]);

          const sum = (fn) => sales.items.reduce((acc, o) => acc + fn(o), 0);
          const total = sum((o) => Number(o.total_amount));
          const paid = sum((o) => Number(o.paid_amount));
          const outstanding = total - paid;

          App.fill(ordersBox,
            App.h('div', { class: 'grid cols-3' },
              money('订单总额', total, sales.total + ' 张销售订单'),
              money('已收', paid, '实际到账金额'),
              money('未收', outstanding, outstanding > 0 ? '账期内的应收' : '全部收齐', outstanding > 0 ? 'warn' : '')
            ),
            App.h('div', { class: 'mt-18' },
              App.card({
                title: '销售订单资金状态',
                desc: '履约和资金是两列独立的标签——它们可以任意组合',
                tight: true,
                body: App.table({
                  empty: '没有销售订单',
                  columns: [
                    { title: '订单号', render: (r) => App.h('span', { class: 'mono' }, r.order_no) },
                    { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
                    { title: '履约（货）', render: (r) => App.pill('fulfillment', r.fulfillment_status) },
                    { title: '资金（钱）', render: (r) => App.pill('payment', r.payment_status) },
                    { title: '总额', align: 'right', render: (r) => App.money(r.total_amount) },
                    { title: '已收', align: 'right', render: (r) => App.money(r.paid_amount) },
                    {
                      title: '未收', align: 'right',
                      render: (r) => {
                        const v = Number(r.total_amount) - Number(r.paid_amount);
                        return App.h('span', { class: 'num strong', style: { color: v > 0 ? 'var(--bad)' : 'var(--muted)' } },
                          App.money(v));
                      },
                    },
                    {
                      title: '操作', align: 'right',
                      render: (r) => {
                        const v = Number(r.total_amount) - Number(r.paid_amount);
                        return (canSettle && v > 0)
                          ? App.btn('登记回款', { cls: 'soft', sm: true, onClick: () => pay(r, v) })
                          : null;
                      },
                    },
                  ],
                  rows: sales.items,
                }),
              })
            )
          );

          App.fill(payBox, App.card({
            title: '收款记录',
            desc: '每一笔钱都有单据、金额、流水号和操作人',
            tight: true,
            body: App.table({
              empty: '还没有收款记录',
              columns: [
                { title: '时间', width: '120px', render: (r) => App.h('span', { class: 'cell-muted' }, App.dt(r.created_at)) },
                { title: '方向', render: (r) => App.h('span', { class: 'pill pill-ok' }, App.label('direction', r.direction)) },
                { title: '关联订单', render: (r) => App.h('span', { class: 'mono cell-muted' }, r.ref_type + ' #' + r.ref_id) },
                { title: '金额', align: 'right', render: (r) => App.h('span', { class: 'num strong' }, App.money(r.amount)) },
                { title: '银行流水号', render: (r) => App.h('span', { class: 'mono' }, r.voucher_no) },
                { title: '备注', render: (r) => r.remark },
              ],
              rows: payments.items,
            }),
          }));
        } catch (e) {
          App.fill(ordersBox, App.card({ title: '加载失败', body: App.banner('', e.message, 'warn') }));
          App.fill(payBox);
        }
      }

      async function pay(order, outstanding) {
        const ok = await App.formModal({
          title: '登记回款',
          desc: '这是唯一能改变资金状态的动作。金额不能超过未收金额。',
          submitText: '确认登记',
          fields: [
            { name: 'amount', label: '本次收款金额', type: 'number', required: true,
              value: outstanding, step: '0.01', hint: '未收金额：' + App.money(outstanding) },
            { name: 'voucher_no', label: '银行流水号', required: true, placeholder: '例如 BK20261217001' },
            { name: 'remark', label: '备注', type: 'textarea', placeholder: '选填' },
          ],
          onSubmit: (v) => App.post('/api/finance/inbound', {
            sales_order_id: order.id, amount: String(v.amount),
            voucher_no: v.voucher_no, remark: v.remark,
          }),
        });
        if (ok) { App.toast('回款已登记', 'ok', '资金状态由实际到账金额决定'); load(); }
      }

      App.fill(root,
        App.banner('货和钱彻底分离',
          '被分析的原系统把"全部发货"直接写成"已收款"——钱到没到账根本不参与判断。' +
          '这里收款是一个完全独立的动作，只有财务登记实际到账才改变资金状态；' +
          '而且管货的人（操作员）没有收款权限，这是"货钱分离"在组织上的体现。'),
        App.h('div', { class: 'mt-18' }, ordersBox),
        App.h('div', { class: 'mt-18' }, payBox)
      );
      await load();
    },
  };

  function money(label, value, note, tone) {
    return App.h('div', { class: 'metric ' + (tone === 'warn' ? 'accent' : '') },
      App.h('div', { class: 'metric-label' }, label),
      App.h('div', { class: 'metric-value' }, App.money(value)),
      App.h('div', { class: 'metric-note' }, note)
    );
  }
})();
