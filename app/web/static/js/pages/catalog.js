/* ============================================================
   catalog.js —— 目录与关联
   ------------------------------------------------------------
   七个标签页：商品、资质、商家凭证、仓库、供应关联、销售关联、发票口径。
   每个标签页只有"有权限的角色"才看得到——这是按权限矩阵渲染的。

   ★ 2026-12 改造后的三条业务规则（页面上处处体现）：
     1. 税率和发票类型只在"发票口径"里定，由 SPD 管理员维护
     2. 售价 = 收购价 × 倍数，管理员填倍数、不填价格
     3. 关联可以停用（软删除），停用后不能再用于新下单
   ============================================================ */

(function () {
  'use strict';
  const App = window.App;

  const AUDIT_FILTER = [
    { value: '', label: '全部状态' },
    { value: 'pending', label: '待审核' },
    { value: 'approved', label: '已通过' },
    { value: 'rejected', label: '已驳回' },
  ];

  const INVOICE_TYPES = [
    { value: 'special_vat', label: '增值税专用发票' },
    { value: 'normal_vat', label: '增值税普通发票' },
    { value: 'electronic', label: '电子发票' },
    { value: 'none', label: '不开票' },
  ];

  /** 收购价 = 基准价 × (1 - 扣率/100)，和后端 supply_price 同一个公式 */
  const costOf = (rel) => Number(rel.base_price) * (100 - Number(rel.discount_rate || 0)) / 100;
  const round2 = (n) => Math.round(n * 100) / 100;

  App.pages.catalog = {
    title: '目录与关联',
    sub: '商品、资质、凭证、仓库，以及"谁供什么货、卖给谁多少钱"',

    render: async function (root) {
      const tabs = [];
      if (App.can('catalog', 'read')) tabs.push({ id: 'skus', label: '商品' });
      if (App.can('qualification', 'read')) tabs.push({ id: 'quals', label: '资质文件' });
      if (App.can('credential', 'read')) tabs.push({ id: 'creds', label: '商家凭证' });
      if (App.can('warehouse', 'read')) tabs.push({ id: 'warehouses', label: '仓库' });
      if (App.can('supply_relation', 'read')) tabs.push({ id: 'supply', label: '供应关联' });
      if (App.can('sales_relation', 'read')) tabs.push({ id: 'sales', label: '销售关联' });
      if (App.can('invoice_profile', 'read')) tabs.push({ id: 'invoice', label: '发票口径' });

      if (!tabs.length) {
        return App.fill(root, App.card({ title: '没有可看的内容', body: App.empty('当前身份在目录模块没有任何权限') }));
      }

      const state = { tab: tabs[0].id, filters: {} };
      const tabsEl = App.h('div', {});
      const barEl = App.h('div', {});
      const box = App.h('div', {});

      const RENDER = {
        skus: renderSkus, quals: renderQuals, creds: renderCreds,
        warehouses: renderWarehouses, supply: renderSupply, sales: renderSales,
        invoice: renderInvoice,
      };

      function chrome() {
        App.fill(tabsEl, App.tabs({
          items: tabs, active: state.tab,
          onChange: (id) => { state.tab = id; state.filters = {}; chrome(); load(); },
        }));
      }

      async function load() {
        App.fill(box, App.loading());
        try {
          const bar = await RENDER[state.tab](box, state.filters, load);
          App.fill(barEl, bar || null);
        } catch (e) {
          App.fill(barEl);
          App.fill(box, App.card({ title: '加载失败', body: App.banner('', e.message, 'warn') }));
        }
      }

      /** 发票口径下拉选项（关联修改时用） */
      async function profileOptions() {
        const page = await App.get('/api/invoice-profiles?size=100').catch(() => ({ items: [] }));
        return page.items.map((p) => ({
          value: p.id,
          label: p.name + '（' + App.label('invoice_type', p.invoice_type) + ' · ' + App.num(p.tax_rate) + '%）',
        }));
      }

      const profileText = (r) =>
        r.invoice_type
          ? App.label('invoice_type', r.invoice_type) + ' · ' + App.num(r.tax_rate) + '%'
          : '未配置';

      const activePill = (r) =>
        r.is_active
          ? App.h('span', { class: 'pill pill-ok' }, '启用中')
          : App.h('span', { class: 'pill pill-muted' }, '已停用');

      /** "显示已停用"开关 */
      function inactiveToggle(filters, reload) {
        const wrap = App.h('label', { class: 'small muted', style: { display: 'inline-flex', gap: '6px', alignItems: 'center', cursor: 'pointer' } });
        const cb = App.h('input', { type: 'checkbox' });
        cb.checked = !!filters.include_inactive;
        cb.addEventListener('change', () => { filters.include_inactive = cb.checked; reload(); });
        wrap.appendChild(cb);
        wrap.appendChild(document.createTextNode('显示已停用'));
        return wrap;
      }

      App.fill(root, App.h('div', { class: 'card' }, tabsEl, barEl), App.h('div', { class: 'mt-18' }, box));
      chrome();
      await load();

      /* ================= 商品 ================= */
      async function renderSkus(box, filters, reload) {
        const kw = App.h('input', { class: 'input', placeholder: '按名称或编码搜索', value: filters.keyword || '' });
        kw.addEventListener('keydown', (e) => { if (e.key === 'Enter') { filters.keyword = kw.value; reload(); } });

        const actions = [App.btn('搜索', { sm: true, icon: 'search', onClick: () => { filters.keyword = kw.value; reload(); } })];
        if (App.can('catalog', 'create')) {
          actions.push(App.btn('新建商品', { cls: 'primary', sm: true, icon: 'plus', onClick: createSku }));
        }

        const page = await App.get('/api/skus' + App.qs({ keyword: filters.keyword || '', size: 100 }));

        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有商品',
            columns: [
              { title: '编码', render: (r) => App.h('span', { class: 'mono' }, r.code) },
              { title: '名称', render: (r) => App.h('span', { class: 'cell-strong' }, r.name) },
              { title: '类型', render: (r) => App.h('span', { class: 'pill pill-muted' }, App.label('sku_type', r.sku_type)) },
              { title: '型号', render: (r) => r.model },
              { title: '类别 / 产地', render: (r) => [r.category, r.origin].filter(Boolean).join(' · ') },
              { title: '厂商', render: (r) => App.orgName(r.vendor_org_id) },
              { title: '状态', render: (r) => r.is_archived ? App.pill('fulfillment', 'cancelled') : App.h('span', { class: 'pill pill-ok' }, '在售') },
              {
                title: '操作', align: 'right',
                render: (r) => (!r.is_archived && App.can('catalog', 'delete'))
                  ? App.btn('归档', { sm: true, onClick: () => archive(r) })
                  : null,
              },
            ],
            rows: page.items,
          }),
        }));

        return App.h('div', { class: 'filters' }, kw, App.h('span', { class: 'spacer' }), actions);
      }

      async function createSku() {
        const ok = await App.formModal({
          title: '新建商品',
          desc: '编码创建后不可修改。资质可以一起交，也可以之后再传——两种都行。',
          submitText: '创建',
          fields: [
            { name: 'sku_type', label: '类型', type: 'select', required: true,
              options: [{ value: 'reagent', label: '试剂' }, { value: 'instrument', label: '仪器' }] },
            { name: 'code', label: '编码', required: true, placeholder: '例如 RGT-2026-001' },
            { name: 'name', label: '名称', required: true, placeholder: '例如 化学发光试剂盒' },
            { name: 'model', label: '型号', placeholder: '选填' },
            { name: 'category', label: '类别', placeholder: '科研 / 医疗 / 质控' },
            { name: 'origin', label: '产地', placeholder: '国产 / 进口' },
            { name: 'qualification_type', label: '资质类型（选填）', placeholder: '例如 注册证 / 生产许可证',
              hint: '填了下面三项就一起提交；留空则只建商品' },
            { name: 'file_name', label: '资质文件名', placeholder: '例如 注册证-2026.pdf' },
            { name: 'file_path', label: '资质文件路径', placeholder: '/uploads/qual/xxx.pdf' },
            { name: 'valid_from', label: '资质生效日期', type: 'date' },
            { name: 'valid_to', label: '资质失效日期', type: 'date', hint: '留空表示长期有效' },
          ],
          onSubmit: (v) => {
            const body = {
              sku_type: v.sku_type, code: v.code, name: v.name,
              model: v.model, category: v.category, origin: v.origin,
            };
            // 只有"资质类型 + 文件名 + 路径"都填了才一起提交
            if (v.qualification_type && v.file_name && v.file_path) {
              body.qualification = {
                qualification_type: v.qualification_type,
                file_name: v.file_name,
                file_path: v.file_path,
                valid_from: v.valid_from || null,
                valid_to: v.valid_to || null,
              };
            } else if (v.qualification_type || v.file_name || v.file_path) {
              throw new Error('资质要么三项都填（类型 / 文件名 / 路径），要么都留空');
            }
            return App.post('/api/skus', body);
          },
        });
        if (ok) { App.toast('商品已创建', 'ok', '如果一起交了资质，记得去"资质文件"看审核状态'); await App.loadRefs(); load(); }
      }

      async function archive(row) {
        const sure = await App.confirm({
          title: '归档商品',
          message: '归档是"软删除"：商品不再出现在新订单里，但历史订单和库存流水仍然对得上账。确认归档「' + row.name + '」？',
          confirmText: '确认归档',
          tone: 'danger',
        });
        if (!sure) return;
        try {
          await App.post('/api/skus/' + row.id + '/archive');
          App.toast('已归档', 'ok');
          await App.loadRefs();
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      /* ================= 资质 ================= */
      async function renderQuals(box, filters, reload) {
        const sel = App.h('select', { class: 'select' },
          AUDIT_FILTER.map((f) => App.h('option', { value: f.value }, f.label))
        );
        sel.value = filters.audit_status || '';
        sel.addEventListener('change', () => { filters.audit_status = sel.value; reload(); });

        const actions = [];
        if (App.can('qualification', 'create')) {
          actions.push(App.btn('提交资质', { cls: 'primary', sm: true, icon: 'plus', onClick: createQual }));
        }

        const page = await App.get('/api/qualifications' + App.qs({ audit_status: filters.audit_status || '', size: 100 }));

        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有资质文件',
            columns: [
              { title: '商品', render: (r) => App.skuName(r.sku_id) },
              { title: '类型', render: (r) => App.h('span', { class: 'cell-strong' }, r.qualification_type) },
              { title: '文件', render: (r) => App.h('span', { class: 'cell-muted truncate' }, r.file_name) },
              { title: '有效期', render: (r) => r.valid_to ? App.date(r.valid_to) : '长期' },
              { title: '效期状态', render: (r) => r.expiry_state ? App.pill('expiry', r.expiry_state) : '—' },
              { title: '审核', render: (r) => App.pill('audit', r.audit_status) },
              { title: '驳回原因', render: (r) => r.reject_reason ? App.h('span', { class: 'cell-muted' }, r.reject_reason) : '—' },
              {
                title: '操作', align: 'right',
                render: (r) => (r.audit_status === 'pending' && App.can('qualification', 'approve'))
                  ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } },
                      App.btn('通过', { cls: 'soft', sm: true, onClick: () => review('qualifications', r, true, reload) }),
                      App.btn('驳回', { cls: 'danger', sm: true, onClick: () => review('qualifications', r, false, reload) })
                    )
                  : null,
              },
            ],
            rows: page.items,
          }),
        }));

        return App.h('div', { class: 'filters' }, sel, App.h('span', { class: 'spacer' }), actions);
      }

      async function createQual() {
        if (!App.refs.skus.length) return App.toast('先创建商品', 'warn');
        const ok = await App.formModal({
          title: '提交资质文件',
          desc: '提交后进入待审核，由 SPD 管理员人工确认。',
          submitText: '提交',
          fields: [
            { name: 'sku_id', label: '商品', type: 'select', required: true,
              options: App.options(App.refs.skus, (s) => s.name + '（' + s.code + '）') },
            { name: 'qualification_type', label: '资质类型', required: true, placeholder: '例如 注册证 / 生产许可证' },
            { name: 'file_name', label: '文件名', required: true, placeholder: '例如 注册证-2026.pdf' },
            { name: 'file_path', label: '文件路径', required: true, placeholder: '/uploads/qual/xxx.pdf' },
            { name: 'valid_from', label: '生效日期', type: 'date' },
            { name: 'valid_to', label: '失效日期', type: 'date', hint: '留空表示长期有效' },
          ],
          onSubmit: (v) => App.post('/api/qualifications', {
            sku_id: Number(v.sku_id), qualification_type: v.qualification_type,
            file_name: v.file_name, file_path: v.file_path,
            valid_from: v.valid_from || null, valid_to: v.valid_to || null,
          }),
        });
        if (ok) { App.toast('已提交，等待审核', 'ok'); load(); }
      }

      /* ================= 商家凭证 ================= */
      async function renderCreds(box, filters, reload) {
        const sel = App.h('select', { class: 'select' },
          AUDIT_FILTER.map((f) => App.h('option', { value: f.value }, f.label))
        );
        sel.value = filters.audit_status || '';
        sel.addEventListener('change', () => { filters.audit_status = sel.value; reload(); });

        const actions = [];
        if (App.can('credential', 'create')) {
          actions.push(App.btn('提交凭证', { cls: 'primary', sm: true, icon: 'plus', onClick: createCred }));
        }

        const page = await App.get('/api/credentials' + App.qs({ audit_status: filters.audit_status || '', size: 100 }));

        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有凭证',
            columns: [
              { title: '商家', render: (r) => App.orgName(r.merchant_org_id) },
              { title: '类型', render: (r) => App.h('span', { class: 'cell-strong' }, r.credential_type) },
              { title: '证件号', render: (r) => App.h('span', { class: 'mono' }, r.credential_no || '—') },
              { title: '发证机关', render: (r) => r.issuer },
              { title: '有效期', render: (r) => r.valid_to ? App.date(r.valid_to) : '长期' },
              { title: '效期状态', render: (r) => r.expiry_state ? App.pill('expiry', r.expiry_state) : '—' },
              { title: '审核', render: (r) => App.pill('audit', r.audit_status) },
              {
                title: '操作', align: 'right',
                render: (r) => (r.audit_status === 'pending' && App.can('credential', 'approve'))
                  ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } },
                      App.btn('通过', { cls: 'soft', sm: true, onClick: () => review('credentials', r, true, reload) }),
                      App.btn('驳回', { cls: 'danger', sm: true, onClick: () => review('credentials', r, false, reload) })
                    )
                  : null,
              },
            ],
            rows: page.items,
          }),
        }));

        return App.h('div', { class: 'filters' }, sel, App.h('span', { class: 'spacer' }), actions);
      }

      async function createCred() {
        const ok = await App.formModal({
          title: '提交商家凭证',
          desc: '提交后进入待审核。',
          submitText: '提交',
          fields: [
            { name: 'credential_type', label: '凭证类型', required: true, placeholder: '例如 营业执照 / 经营许可证' },
            { name: 'credential_no', label: '证件号', placeholder: '选填' },
            { name: 'issuer', label: '发证机关', placeholder: '选填' },
            { name: 'file_path', label: '文件路径', placeholder: '/uploads/cred/xxx.pdf' },
            { name: 'valid_from', label: '生效日期', type: 'date' },
            { name: 'valid_to', label: '失效日期', type: 'date' },
            { name: 'remark', label: '备注', type: 'textarea' },
          ],
          onSubmit: (v) => App.post('/api/credentials', {
            credential_type: v.credential_type, credential_no: v.credential_no,
            issuer: v.issuer, file_path: v.file_path,
            valid_from: v.valid_from || null, valid_to: v.valid_to || null, remark: v.remark,
          }),
        });
        if (ok) { App.toast('已提交，等待审核', 'ok'); load(); }
      }

      /* ================= 仓库 ================= */
      async function renderWarehouses(box, filters, reload) {
        const actions = [];
        if (App.can('warehouse', 'create')) {
          actions.push(App.btn('新建仓库', { cls: 'primary', sm: true, icon: 'plus', onClick: createWarehouse }));
        }
        const page = await App.get('/api/warehouses?size=100');
        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有仓库',
            columns: [
              { title: 'ID', width: '80px', render: (r) => App.h('span', { class: 'mono cell-muted' }, '#' + r.id) },
              { title: '仓库名称', render: (r) => App.h('span', { class: 'cell-strong' }, r.name) },
              { title: '所属组织', render: (r) => App.orgName(r.owner_org_id) },
            ],
            rows: page.items,
          }),
        }));
        return App.h('div', { class: 'filters' },
          App.h('span', { class: 'small muted' }, '库存数字是按"仓库 × 商品"算的'), App.h('span', { class: 'spacer' }), actions);
      }

      async function createWarehouse() {
        const ok = await App.formModal({
          title: '新建仓库',
          submitText: '创建',
          fields: [{ name: 'name', label: '仓库名称', required: true, placeholder: '例如 SPD 天津中心仓' }],
          onSubmit: (v) => App.post('/api/warehouses', v),
        });
        if (ok) { App.toast('仓库已创建', 'ok'); await App.loadRefs(); load(); }
      }

      /* ================= 供应关联 ================= */
      async function renderSupply(box, filters, reload) {
        const actions = [];
        if (App.can('supply_relation', 'create')) {
          actions.push(App.btn('建立供应关联', { cls: 'primary', sm: true, icon: 'plus', onClick: createSupplyRel }));
        }
        const page = await App.get('/api/supply-relations' + App.qs({ size: 100, include_inactive: !!filters.include_inactive }));

        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有供应关联',
            emptyDesc: '供应关联决定"能不能下采购单"和进价',
            columns: [
              { title: '商品', render: (r) => App.skuName(r.sku_id) },
              { title: '供货商家', render: (r) => App.orgName(r.merchant_org_id) },
              { title: '厂商', render: (r) => App.orgName(r.vendor_org_id) },
              { title: '基准价', align: 'right', render: (r) => App.money(r.base_price) },
              { title: '扣率', align: 'right', render: (r) => App.num(r.discount_rate) + '%' },
              { title: '收购价', align: 'right', render: (r) => App.h('span', { class: 'cell-strong' }, App.money(r.cost_price)) },
              { title: '发票口径', render: (r) => App.h('span', { class: 'cell-muted' }, profileText(r)) },
              { title: '货期', align: 'right', render: (r) => r.lead_time_days + ' 天' },
              { title: '状态', render: activePill },
              {
                title: '操作', align: 'right',
                render: (r) => {
                  const btns = [];
                  if (App.can('supply_relation', 'update')) {
                    btns.push(App.btn('修改', { sm: true, onClick: () => editSupplyRel(r) }));
                  }
                  if (App.can('supply_relation', 'delete')) {
                    btns.push(r.is_active
                      ? App.btn('停用', { sm: true, cls: 'danger', onClick: () => toggleSupply(r, false) })
                      : App.btn('启用', { sm: true, cls: 'soft', onClick: () => toggleSupply(r, true) }));
                  }
                  return btns.length
                    ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } }, btns)
                    : null;
                },
              },
            ],
            rows: page.items,
          }),
        }));

        return App.h('div', { class: 'filters' },
          App.h('span', { class: 'small muted' }, '供应关联决定"能不能下采购单"和进价；税率由管理员统一配置'),
          inactiveToggle(filters, reload),
          App.h('span', { class: 'spacer' }), actions);
      }

      async function createSupplyRel() {
        const merchants = App.refs.orgs.filter((o) => o.org_type === 'merchant');
        if (!App.refs.skus.length) return App.toast('先创建商品', 'warn');
        if (!merchants.length) return App.toast('还没有商家组织', 'warn', '先让 SPD 管理员开户商家');

        const ok = await App.formModal({
          title: '建立供应关联',
          desc: '约定"这个商品由哪个商家供、基准价多少"。税率和发票类型不在这里填——由管理员在"发票口径"里统一配置。',
          submitText: '创建',
          fields: [
            { name: 'sku_id', label: '商品', type: 'select', required: true,
              options: App.options(App.refs.skus, (s) => s.name + '（' + s.code + '）') },
            { name: 'merchant_org_id', label: '供货商家', type: 'select', required: true, options: App.options(merchants) },
            { name: 'base_price', label: '基准价', required: true, placeholder: '例如 120.00', hint: '金额用字符串传，避免浮点误差' },
            { name: 'discount_rate', label: '扣率 %', value: '0' },
            { name: 'lead_time_days', label: '货期（天）', type: 'number', value: 0 },
          ],
          live: (v) => {
            const base = Number(v.base_price || 0);
            const disc = Number(v.discount_rate || 0);
            if (!base) return '';
            return '收购价（扣完扣率）= ' + App.money(round2(base * (100 - disc) / 100));
          },
          onSubmit: (v) => App.post('/api/supply-relations', {
            sku_id: Number(v.sku_id), merchant_org_id: Number(v.merchant_org_id),
            base_price: String(v.base_price), discount_rate: String(v.discount_rate || '0'),
            lead_time_days: Number(v.lead_time_days || 0),
          }),
        });
        if (ok) {
          App.toast('供应关联已建立', 'ok', '医院要能下单，还需要管理员建一条"销售关联"');
          load();
        }
      }

      async function editSupplyRel(row) {
        const isVendor = App.role() === 'vendor';
        const fields = [];
        if (isVendor) {
          fields.push({ name: 'base_price', label: '基准价', required: true, value: row.base_price,
            hint: '定价权在厂商，管理员改不了' });
        }
        fields.push({ name: 'discount_rate', label: '扣率 %', value: row.discount_rate });
        fields.push({ name: 'lead_time_days', label: '货期（天）', type: 'number', value: row.lead_time_days });
        if (!isVendor) {
          const options = await profileOptions();
          fields.push({ name: 'invoice_profile_id', label: '发票口径', type: 'select', options: options,
            value: row.invoice_profile_id, hint: '只有管理员能改；厂商建关联时系统自动套用默认口径' });
        }

        const ok = await App.formModal({
          title: '修改供应关联',
          desc: '改基准价或扣率后，依赖它的销售关联会按倍数自动重算售价。',
          submitText: '保存',
          fields: fields,
          live: (v) => {
            const base = Number(v.base_price !== undefined ? v.base_price : row.base_price);
            const disc = Number(v.discount_rate || 0);
            if (!base) return '';
            return '收购价（扣完扣率）= ' + App.money(round2(base * (100 - disc) / 100));
          },
          onSubmit: (v) => {
            const body = {
              discount_rate: String(v.discount_rate || '0'),
              lead_time_days: Number(v.lead_time_days || 0),
            };
            if (isVendor) body.base_price = String(v.base_price);
            else if (v.invoice_profile_id) body.invoice_profile_id = Number(v.invoice_profile_id);
            return App.patch('/api/supply-relations/' + row.id, body);
          },
        });
        if (ok) { App.toast('已保存', 'ok'); load(); }
      }

      async function toggleSupply(row, active) {
        const sure = await App.confirm({
          title: active ? '启用供应关联' : '停用供应关联',
          message: active
            ? '恢复后可以重新用于下采购单。'
            : '停用是"软删除"：不能再用于新下单，但历史订单和流水仍然对得上账。确认停用？',
          confirmText: active ? '确认启用' : '确认停用',
          tone: active ? '' : 'danger',
        });
        if (!sure) return;
        try {
          await App.post('/api/supply-relations/' + row.id + (active ? '/activate' : '/deactivate'));
          App.toast(active ? '已启用' : '已停用', 'ok');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      /* ================= 销售关联 ================= */
      async function renderSales(box, filters, reload) {
        const actions = [];
        if (App.can('sales_relation', 'create')) {
          actions.push(App.btn('建立销售关联', { cls: 'primary', sm: true, icon: 'plus', onClick: createSalesRel }));
        }
        const page = await App.get('/api/sales-relations' + App.qs({ size: 100, include_inactive: !!filters.include_inactive }));

        App.fill(box, App.card({
          tight: true,
          body: App.table({
            empty: '没有销售关联',
            emptyDesc: '没有销售关联的商品，医院是看不到、也下不了单的',
            columns: [
              { title: '商品', render: (r) => App.skuName(r.sku_id) },
              { title: '医院', render: (r) => App.orgName(r.hospital_org_id) },
              { title: '交易主体 SPD', render: (r) => App.orgName(r.spd_org_id) },
              { title: '收购价', align: 'right', render: (r) => App.money(r.cost_price) },
              { title: '倍数', align: 'right', render: (r) => App.h('span', { class: 'mono' }, '× ' + App.num(r.markup_rate)) },
              { title: '售价', align: 'right', render: (r) => App.h('span', { class: 'cell-strong' }, App.money(r.sale_price)) },
              { title: '发票口径', render: (r) => App.h('span', { class: 'cell-muted' }, profileText(r)) },
              { title: '状态', render: activePill },
              {
                title: '操作', align: 'right',
                render: (r) => {
                  const btns = [];
                  if (App.can('sales_relation', 'update')) {
                    btns.push(App.btn('改倍数', { sm: true, onClick: () => editSalesRel(r) }));
                  }
                  if (App.can('sales_relation', 'delete')) {
                    btns.push(r.is_active
                      ? App.btn('停用', { sm: true, cls: 'danger', onClick: () => toggleSales(r, false) })
                      : App.btn('启用', { sm: true, cls: 'soft', onClick: () => toggleSales(r, true) }));
                  }
                  return btns.length
                    ? App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } }, btns)
                    : null;
                },
              },
            ],
            rows: page.items,
          }),
        }));

        return App.h('div', { class: 'filters' },
          App.h('span', { class: 'small muted' }, '售价 = 收购价 × 倍数；交易主体锁死在关联上，下单后不会自动更换'),
          inactiveToggle(filters, reload),
          App.h('span', { class: 'spacer' }), actions);
      }

      async function createSalesRel() {
        const hospitals = App.refs.orgs.filter((o) => o.org_type === 'hospital');
        if (!hospitals.length) return App.toast('还没有医院组织', 'warn', '先开户医院，并让它归属到本 SPD');
        if (!App.refs.skus.length) return App.toast('先创建商品', 'warn');

        const rels = (await App.get('/api/supply-relations?size=100').catch(() => ({ items: [] }))).items;
        if (!rels.length) return App.toast('还没有供应关联', 'warn', '先让厂商建立供应关联');

        const relById = {};
        rels.forEach((r) => { relById[r.id] = r; });
        const profiles = await profileOptions();

        const ok = await App.formModal({
          title: '建立销售关联',
          desc: '只填加价倍数，售价由系统按"收购价 × 倍数"算出来。医院必须已归属本 SPD，否则后端会拒绝。',
          submitText: '创建',
          fields: [
            { name: 'hospital_org_id', label: '医院', type: 'select', required: true, options: App.options(hospitals) },
            { name: 'supply_relation_id', label: '基于哪条供应关联', type: 'select', required: true,
              options: rels.map((r) => ({
                value: r.id,
                label: App.skuName(r.sku_id) + ' · ' + App.orgName(r.merchant_org_id) + ' · 收购价 ' + App.money(r.cost_price),
              })) },
            { name: 'markup_rate', label: '加价倍数', required: true, value: '1.2',
              hint: '填 1.2 = 收购价的 1.2 倍；填 1 = 平价' },
            { name: 'discount_rate', label: '扣率 %', value: '0' },
            { name: 'invoice_profile_id', label: '发票口径', type: 'select', options: profiles,
              hint: '留默认即可；税率和发票类型只有管理员能定' },
          ],
          live: (v) => {
            const rel = relById[v.supply_relation_id];
            const factor = Number(v.markup_rate || 0);
            if (!rel || !factor) return '';
            return '收购价 ' + App.money(rel.cost_price) + ' × ' + factor + ' = 售价 ' + App.money(round2(Number(rel.cost_price) * factor));
          },
          onSubmit: (v) => {
            const rel = relById[v.supply_relation_id];
            return App.post('/api/sales-relations', {
              hospital_org_id: Number(v.hospital_org_id),
              sku_id: rel.sku_id,
              supply_relation_id: Number(v.supply_relation_id),
              markup_rate: String(v.markup_rate),
              discount_rate: String(v.discount_rate || '0'),
              invoice_profile_id: v.invoice_profile_id ? Number(v.invoice_profile_id) : null,
            });
          },
        });
        if (ok) { App.toast('销售关联已建立', 'ok', '医院现在能在下单弹窗里看到这个商品了'); load(); }
      }

      async function editSalesRel(row) {
        const profiles = await profileOptions();
        const ok = await App.formModal({
          title: '调整加价倍数',
          desc: '售价不用手填——改倍数，系统按"收购价 × 倍数"重算。',
          submitText: '保存',
          fields: [
            { name: 'markup_rate', label: '加价倍数', required: true, value: row.markup_rate },
            { name: 'discount_rate', label: '扣率 %', value: row.discount_rate },
            { name: 'invoice_profile_id', label: '发票口径', type: 'select', options: profiles, value: row.invoice_profile_id },
          ],
          live: (v) => {
            const factor = Number(v.markup_rate || 0);
            if (!factor || row.cost_price === null || row.cost_price === undefined) return '';
            return '收购价 ' + App.money(row.cost_price) + ' × ' + factor + ' = 售价 ' + App.money(round2(Number(row.cost_price) * factor));
          },
          onSubmit: (v) => App.patch('/api/sales-relations/' + row.id, {
            markup_rate: String(v.markup_rate),
            discount_rate: String(v.discount_rate || '0'),
            invoice_profile_id: v.invoice_profile_id ? Number(v.invoice_profile_id) : null,
          }),
        });
        if (ok) { App.toast('已保存', 'ok'); load(); }
      }

      async function toggleSales(row, active) {
        const sure = await App.confirm({
          title: active ? '启用销售关联' : '停用销售关联',
          message: active
            ? '恢复后医院可以重新用它下单。'
            : '停用后医院不能再用这条关联下单；历史订单不受影响。确认停用？',
          confirmText: active ? '确认启用' : '确认停用',
          tone: active ? '' : 'danger',
        });
        if (!sure) return;
        try {
          await App.post('/api/sales-relations/' + row.id + (active ? '/activate' : '/deactivate'));
          App.toast(active ? '已启用' : '已停用', 'ok');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      /* ================= 发票口径 ================= */
      async function renderInvoice(box, filters, reload) {
        const actions = [];
        if (App.can('invoice_profile', 'create')) {
          actions.push(App.btn('新建口径', { cls: 'primary', sm: true, icon: 'plus', onClick: createProfile }));
        }
        const page = await App.get('/api/invoice-profiles' + App.qs({ size: 100, include_inactive: !!filters.include_inactive }));

        App.fill(box,
          App.h('div', { style: { marginBottom: '14px' } },
            App.banner('为什么税率要统一管',
              '同一个 SPD 的同一批货，采购和销售如果各填一个税率，财务对账时就是一笔糊涂账。' +
              '所以税率和发票类型只在这里定义一次，关联建立时自动套用——厂商和商家只能看，不能填。')
          ),
          App.card({
            tight: true,
            body: App.table({
              empty: '还没有发票口径',
              emptyDesc: '管理员先建一条，否则新关联的税率会记成 0',
              columns: [
                { title: '名称', render: (r) => App.h('span', { class: 'cell-strong' }, r.name) },
                { title: '发票类型', render: (r) => App.label('invoice_type', r.invoice_type) },
                { title: '税率', align: 'right', render: (r) => App.num(r.tax_rate) + '%' },
                { title: '默认', render: (r) => r.is_default ? App.h('span', { class: 'pill pill-ok' }, '默认') : '—' },
                { title: '状态', render: activePill },
                {
                  title: '操作', align: 'right',
                  render: (r) => {
                    if (!App.can('invoice_profile', 'update')) return null;
                    const btns = [App.btn('修改', { sm: true, onClick: () => editProfile(r) })];
                    if (!r.is_default && r.is_active) {
                      btns.push(App.btn('设为默认', { sm: true, cls: 'soft', onClick: () => setDefault(r) }));
                    }
                    if (r.is_active && !r.is_default && App.can('invoice_profile', 'delete')) {
                      btns.push(App.btn('停用', { sm: true, cls: 'danger', onClick: () => stopProfile(r) }));
                    }
                    return App.h('div', { class: 'btn-row', style: { justifyContent: 'flex-end' } }, btns);
                  },
                },
              ],
              rows: page.items,
            }),
          })
        );

        return App.h('div', { class: 'filters' },
          inactiveToggle(filters, reload),
          App.h('span', { class: 'spacer' }), actions);
      }

      async function createProfile() {
        const ok = await App.formModal({
          title: '新建发票口径',
          desc: '口径 = 发票类型 + 税率。设为默认后，新建关联会自动套用它。',
          submitText: '创建',
          fields: [
            { name: 'name', label: '名称', required: true, placeholder: '例如 专票 13%' },
            { name: 'invoice_type', label: '发票类型', type: 'select', required: true, options: INVOICE_TYPES },
            { name: 'tax_rate', label: '税率 %', required: true, value: '13' },
            { name: 'is_default', label: '设为默认', type: 'select',
              options: [{ value: 'false', label: '否' }, { value: 'true', label: '是' }] },
          ],
          onSubmit: (v) => App.post('/api/invoice-profiles', {
            name: v.name, invoice_type: v.invoice_type,
            tax_rate: String(v.tax_rate), is_default: v.is_default === 'true',
          }),
        });
        if (ok) { App.toast('发票口径已创建', 'ok'); load(); }
      }

      async function editProfile(row) {
        const ok = await App.formModal({
          title: '修改发票口径',
          desc: '注意：已经建好的关联存的是当时的快照，不会跟着变——历史单据不能被改税率。',
          submitText: '保存',
          fields: [
            { name: 'name', label: '名称', required: true, value: row.name },
            { name: 'invoice_type', label: '发票类型', type: 'select', required: true, options: INVOICE_TYPES, value: row.invoice_type },
            { name: 'tax_rate', label: '税率 %', required: true, value: row.tax_rate },
          ],
          onSubmit: (v) => App.patch('/api/invoice-profiles/' + row.id, {
            name: v.name, invoice_type: v.invoice_type, tax_rate: String(v.tax_rate),
          }),
        });
        if (ok) { App.toast('已保存', 'ok'); load(); }
      }

      async function setDefault(row) {
        try {
          await App.patch('/api/invoice-profiles/' + row.id, { is_default: true });
          App.toast('已设为默认', 'ok', '之后新建的关联会套用这条口径');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      async function stopProfile(row) {
        const sure = await App.confirm({
          title: '停用发票口径',
          message: '停用后不能再用于新关联；已经引用它的历史单据不受影响。确认停用「' + row.name + '」？',
          confirmText: '确认停用',
          tone: 'danger',
        });
        if (!sure) return;
        try {
          await App.post('/api/invoice-profiles/' + row.id + '/deactivate');
          App.toast('已停用', 'ok');
          load();
        } catch (e) { App.toast(e.message, 'bad'); }
      }

      /* ---------- 审核（资质和凭证共用） ---------- */
      async function review(kind, row, approve, reload) {
        let reason = '';
        if (!approve) {
          const ok = await App.formModal({
            title: '驳回',
            submitText: '确认驳回',
            fields: [{ name: 'reason', label: '驳回原因', required: true, type: 'textarea', placeholder: '会显示给提交方' }],
            onSubmit: (v) => { reason = v.reason; return true; },
          });
          if (!ok) return;
        }
        try {
          await App.post('/api/' + kind + '/' + row.id + '/review', { approve: approve, reason: reason });
          App.toast(approve ? '已通过' : '已驳回', 'ok');
          reload();
        } catch (e) { App.toast(e.message, 'bad'); }
      }
    },
  };
})();
