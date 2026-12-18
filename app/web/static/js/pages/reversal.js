/* ============================================================
   reversal.js —— 逆向单据（退货 / 冲销 / 盘点）
   ------------------------------------------------------------
   对应原系统 Q8 缺陷：删单不能冲库存，差异永远挂着。
   这里的规则：逆向必须是单据、必须关联原单据、必须写原因、必须审批，
   而且库存只被"追加的反向流水"改变——历史流水一条都不改。
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  const FILTER = [
    { value: '', label: '全部状态' },
    { value: 'pending', label: '待审批' },
    { value: 'approved', label: '已生效' },
    { value: 'rejected', label: '已驳回' },
  ];

  // 哪些类型"减少库存"、哪些"增加库存"——只用于在界面上给个提示，真正方向由后端引擎决定
  const HINT = {
    purchase_return: '采购退货 → 库存减少',
    wrong_receive: '冲销错误入库 → 库存减少',
    sales_return: '销售退货 → 库存增加',
    wrong_ship: '冲销错误发货 → 库存增加',
    stocktake_gain: '盘点盘盈 → 库存增加',
    stocktake_loss: '盘点盘亏 → 库存减少',
  };

  App.pages.reversal = {
    title: '逆向单据',
    sub: '库存永不被删除改变，只能被反向流水抵消',

    render: async function (root) {
      const canCreate = App.can('reversal', 'create');
      const canApprove = App.can('reversal', 'approve');
      const filters = {};

      const box = App.h('div', {});
      const sel = App.h('select', { class: 'select' },
        FILTER.map((f) => App.h('option', { value: f.value }, f.label))
      );
      sel.addEventListener('change', () => { filters.status = sel.value; load(); });

      const actions = [];
      if (canCreate) actions.push(App.btn('创建逆向单', { cls: 'primary', sm: true, icon: 'plus', onClick: create }));

      async function load() {
        App.fill(box, App.loading());
        try {
          const page = await App.get('/api/reversals' + App.qs({ status_filter: filters.status || '', size: 100 }));
          App.fill(box, App.card({
            tight: true,
            body: App.table({
              empty: '没有逆向单据',
              emptyDesc: canCreate ? '点右上角"创建逆向单"' : '操作员创建后会出现在这里',
              columns: [
                { title: 'ID', width: '70px', render: (r) => App.h('span', { class: 'mono cell-muted' }, '#' + r.id) },
                { title: '类型', render: (r) => App.h('span', { class: 'cell-strong' }, App.label('reversal_type', r.reversal_type)) },
                { title: '商品', render: (r) => App.skuName(r.sku_id) },
                { title: '仓库', render: (r) => App.whName(r.warehouse_id) },
                { title: '数量', align: 'right', render: (r) => App.num(r.quantity) },
                { title: '原单据', render: (r) => App.h('span', { class: 'mono cell-muted' }, r.original_ref_type + ' #' + r.original_ref_id) },
                { title: '原因', render: (r) => r.reason },
                { title: '状态', render: (r) => App.pill('reversal', r.status) },
                {
                  title: '操作', align: 'right',
                  render: (r) => (r.status === 'pending' && canApprove)
                    ? App.btn('审批通过', { cls: 'soft', sm: true, onClick: () => approve(r) })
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
        if (!App.refs.skus.length) return App.toast('先创建商品', 'warn');
        if (!App.refs.warehouses.length) return App.toast('先创建仓库', 'warn');

        const types = Object.keys(App.status.reversal_type).map((k) => ({
          value: k,
          label: App.status.reversal_type[k] + '（' + HINT[k] + '）',
        }));

        const ok = await App.formModal({
          title: '创建逆向单据',
          desc: '创建时**不改库存**——必须等审批通过才写入反向流水。',
          submitText: '创建（待审批）',
          width: 560,
          fields: [
            { name: 'reversal_type', label: '逆向类型', type: 'select', required: true, options: types },
            { name: 'sku_id', label: '商品', type: 'select', required: true,
              options: App.options(App.refs.skus, (s) => s.name + '（' + s.code + '）') },
            { name: 'warehouse_id', label: '仓库', type: 'select', required: true,
              options: App.options(App.refs.warehouses) },
            { name: 'quantity', label: '数量', type: 'number', required: true, value: 1, step: 'any' },
            { name: 'original_ref_type', label: '关联的原单据类型', type: 'select', required: true,
              options: [
                { value: 'sales_order', label: '销售订单' },
                { value: 'supply_order', label: '采购订单' },
              ] },
            { name: 'original_ref_id', label: '原单据 ID', type: 'number', required: true,
              placeholder: '例如 1', hint: '必须关联真实存在的单据，防止"凭空改库存"' },
            { name: 'reason', label: '原因（不少于 5 个字）', type: 'textarea', required: true,
              placeholder: '例如：实收 8 台，错登 10 台，冲销 2 台' },
          ],
          onSubmit: (v) => App.post('/api/reversals', {
            reversal_type: v.reversal_type,
            sku_id: Number(v.sku_id),
            warehouse_id: Number(v.warehouse_id),
            quantity: Number(v.quantity),
            original_ref_type: v.original_ref_type,
            original_ref_id: Number(v.original_ref_id),
            reason: v.reason,
          }),
        });
        if (ok) { App.toast('逆向单已创建', 'ok', '等待审批，库存暂未变化'); load(); }
      }

      async function approve(row) {
        const sure = await App.confirm({
          title: '审批通过',
          message: '通过后会追加一条反向流水，库存随之变化；历史流水不会被修改。确认通过？',
          confirmText: '确认通过',
        });
        if (!sure) return;
        try {
          await App.post('/api/reversals/' + row.id + '/approve');
          App.toast('已生效', 'ok', '库存靠追加反向流水抵消，历史流水未改动');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      App.fill(root,
        App.h('div', { class: 'card' },
          App.h('div', { class: 'filters' }, sel, App.h('span', { class: 'spacer' }), actions)
        ),
        App.h('div', { class: 'mt-18' }, box),
        App.h('div', { class: 'mt-18' },
          App.banner('为什么库存永远对得上账',
            '库存数量不存在表字段里，而是流水累加出来的。所以"改库存"只有一个办法：追加一条流水。' +
            '错了就追加一条反向的——入库 +6、发货 −2、退货冲回 +2，库存就是 6。' +
            '被分析的原系统删单后库存不变，差额永远挂着，因为它的库存是"存起来的字段"，改一处就漏一处。')
        )
      );
      await load();
    },
  };
})();
