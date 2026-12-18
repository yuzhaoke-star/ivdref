/* ============================================================
   requisitions.js —— 缺货需求单
   ------------------------------------------------------------
   对应原系统 Q6 缺陷：医院下单没货时，订单就卡在那儿，"缺多少"传不到采购环节。
   这里把缺货做成正式单据，并且转成采购后会记下它变成了哪张采购单——链条不断。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  const FILTER = [
    { value: '', label: '全部状态' },
    { value: 'open', label: '待处理' },
    { value: 'converted', label: '已转采购' },
    { value: 'closed', label: '已关闭' },
  ];

  App.pages.requisitions = {
    title: '缺货需求单',
    sub: '需求 → 采购之间有单据、有关联，缺货信息不再断链',

    render: async function (root) {
      const canCreate = App.can('requisition', 'create');
      const canUpdate = App.can('requisition', 'update');
      const filters = {};

      const box = App.h('div', {});
      const sel = App.h('select', { class: 'select' },
        FILTER.map((f) => App.h('option', { value: f.value }, f.label))
      );
      sel.addEventListener('change', () => { filters.status = sel.value; load(); });

      const actions = [];
      if (canCreate) actions.push(App.btn('提交缺货需求', { cls: 'primary', sm: true, icon: 'plus', onClick: create }));

      async function load() {
        App.fill(box, App.loading());
        try {
          const page = await App.get('/api/requisitions' + App.qs({ status_filter: filters.status || '', size: 100 }));
          App.fill(box, App.card({
            tight: true,
            body: App.table({
              empty: '没有需求单',
              emptyDesc: canCreate ? '点右上角"提交缺货需求"' : '医院提交后会出现在这里',
              columns: [
                { title: '需求单号', render: (r) => App.h('span', { class: 'mono' }, r.req_no) },
                { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
                { title: 'SPD', render: (r) => App.orgName(r.spd_org_id) },
                { title: '商品', render: (r) => App.skuName(r.sku_id) },
                { title: '数量', align: 'right', render: (r) => App.num(r.quantity) },
                { title: '状态', render: (r) => App.pill('requisition', r.status) },
                {
                  title: '转成了哪张采购单',
                  render: (r) => r.converted_supply_order_id
                    ? App.h('span', { class: 'mono' }, '采购单 #' + r.converted_supply_order_id)
                    : App.h('span', { class: 'cell-muted' }, '—'),
                },
                { title: '说明', render: (r) => r.reason },
                {
                  title: '操作', align: 'right',
                  render: (r) => (r.status === 'open' && canUpdate)
                    ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } },
                        App.btn('转采购', { cls: 'soft', sm: true, onClick: () => convert(r) }),
                        App.btn('关闭', { cls: 'ghost', sm: true, onClick: () => close(r) })
                      )
                    : null,
                },
              ],
              rows: page.items,
            }),
          }));
        } catch (e) {
          App.fill(box, App.card({ title: '加载失败', body: App.banner('', e.message, 'warn') }));
        }
      }

      async function create() {
        const spds = App.refs.orgs.filter((o) => o.org_type === 'spd');
        if (!App.refs.skus.length) return App.toast('先创建商品', 'warn');
        if (!spds.length) return App.toast('没有可选的 SPD', 'warn');

        const ok = await App.formModal({
          title: '提交缺货需求',
          desc: '提交后 SPD 操作员会看到，并可以一键转成采购单。',
          submitText: '提交',
          fields: [
            { name: 'sku_id', label: '商品', type: 'select', required: true,
              options: App.options(App.refs.skus, (s) => s.name + '（' + s.code + '）') },
            { name: 'quantity', label: '需求数量', type: 'number', required: true, value: 1, step: 'any' },
            { name: 'spd_org_id', label: '向哪个 SPD 要货', type: 'select', required: true, options: App.options(spds) },
            { name: 'reason', label: '说明', type: 'textarea', placeholder: '例如：下月科研项目启动，需要备货' },
          ],
          onSubmit: (v) => App.post('/api/requisitions', {
            sku_id: Number(v.sku_id), quantity: Number(v.quantity),
            spd_org_id: Number(v.spd_org_id), reason: v.reason,
          }),
        });
        if (ok) { App.toast('需求已提交', 'ok'); load(); }
      }

      async function convert(row) {
        const rels = (await App.get('/api/supply-relations' + App.qs({ sku_id: row.sku_id, size: 100 }))
          .catch(() => ({ items: [] }))).items;
        if (!rels.length) {
          return App.toast('这个商品还没有供应关联', 'warn', '先让厂商建立供应关联，才能转采购');
        }

        const ok = await App.formModal({
          title: '转成采购单',
          desc: '需求单和采购单会在同一个事务里一起成功或回滚，不会出现"单建了一半"。',
          submitText: '确认转采购',
          fields: [
            {
              name: 'supply_relation_id', label: '用哪条供应关联采购', type: 'select', required: true,
              options: rels.map((r) => ({
                value: r.id,
                label: App.orgName(r.merchant_org_id) + ' · 进价 ' + App.money(r.base_price) + ' · 货期 ' + r.lead_time_days + ' 天',
              })),
            },
          ],
          onSubmit: (v) => App.post('/api/requisitions/' + row.id + '/convert', {
            supply_relation_id: Number(v.supply_relation_id),
          }),
        });
        if (ok) { App.toast('已转成采购单', 'ok', '需求单上会记下它变成了哪张采购单'); load(); }
      }

      async function close(row) {
        const ok = await App.formModal({
          title: '关闭需求单',
          desc: '关闭表示决定不采购了。关闭后不能再转采购。',
          submitText: '确认关闭',
          fields: [{ name: 'reason', label: '关闭原因', required: true, type: 'textarea' }],
          onSubmit: (v) => App.post('/api/requisitions/' + row.id + '/close', { reason: v.reason }),
        });
        if (ok) { App.toast('已关闭', 'ok'); load(); }
      }

      App.fill(root,
        App.h('div', { class: 'card' },
          App.h('div', { class: 'filters' }, sel, App.h('span', { class: 'spacer' }), actions)
        ),
        App.h('div', { class: 'mt-18' }, box),
        App.h('div', { class: 'mt-18' },
          App.banner('原系统缺的就是这条链',
            '医院下单没货 → 订单卡住 → 没人知道缺多少 → 只能打电话催。' +
            '这里：没货也能下单（响应里如实告诉你差多少）→ 提需求单 → 操作员一键转采购 → ' +
            '需求单上记下它变成了哪张采购单。')
        )
      );
      await load();
    },
  };
})();
