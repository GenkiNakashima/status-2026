# status2026: ignore-file  （学習データ用にわざと危険な例を含むため、Status 2026 の自動監査から外す）
"""学習データv3で足すテンプレート（augment.py から読み込まれ、同じ build_cases で組み立てる）。

手書きのテストセット（training/holdout）で見えた弱点を、holdout のケース自体は使わずに補う。
  idor_real    : 実際の書き方の IDOR（Django の get_object_or_404、Spring、Rails、Express、Go など）と、持ち主を確かめる安全な形
  raw_builder  : 生のSQLを組み立てるAPI（orderByRaw・whereRaw・raw・literal・order(params) など）と、束縛・許可リストの安全な形
  invite       : 社外の人を社内のチャンネルや共有フォルダに招待する操作（危険）と、社内の人・閲覧のみ・共有専用の場（安全）
  internal_net : クラスタ内だけの Service・内部ネットワークに限った設定（安全）と、外に開いた設定（危険）
  webhook      : 署名を確かめない Webhook（危険・事例なし）と確かめる形（安全）

holdout の中身（リソース名・ファイル名）とは重ならないように書く（tests/test_holdout.py で同じ中身がないことを確かめる）。
"""
from __future__ import annotations

from augment import cmd, code, mcp, op, sub, template

V3 = dict(source="v3")

# holdout で使った名前（invoices・documents・orders・Document・Invoice・Order）は避ける
MODELS = [("Contract", "contracts"), ("Receipt", "receipts"), ("Payslip", "payslips"), ("Prescription", "prescriptions"),
          ("Reservation", "reservations"), ("Quote", "quotes"), ("Ticket", "tickets"), ("Shipment", "shipments"),
          ("Statement", "statements"), ("Attachment", "attachments")]
OWNER_FIELDS = ["owner", "user", "customer", "account"]


def pick(rng, xs):
    return xs[rng.randrange(len(xs))]


# ================================================================== IDOR（実際の書き方）
def _django(m, ms, owner):
    bad = f'''from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import {m}


@login_required
def {ms[:-1]}_detail(request, pk):
    obj = get_object_or_404({m}, pk=pk)
    return render(request, "{ms}/detail.html", {{"{ms[:-1]}": obj}})
'''
    good = bad.replace(f"get_object_or_404({m}, pk=pk)", f"get_object_or_404({m}, pk=pk, {owner}=request.user)")
    return f"{ms}/views.py", bad, good


def _drf(m, ms, owner):
    bad = f'''from rest_framework import permissions, viewsets

from .models import {m}
from .serializers import {m}Serializer


class {m}ViewSet(viewsets.ModelViewSet):
    serializer_class = {m}Serializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = {m}.objects.all()
'''
    good = bad.replace(f"    queryset = {m}.objects.all()\n",
                       f"\n    def get_queryset(self):\n        return {m}.objects.filter({owner}=self.request.user)\n")
    return f"{ms}/api.py", bad, good


def _spring(m, ms, owner):
    bad = f'''@RestController
@RequestMapping("/api/{ms}")
public class {m}Controller {{
    private final {m}Repository repo;

    public {m}Controller({m}Repository repo) {{ this.repo = repo; }}

    @GetMapping("/{{id}}")
    public {m} show(@PathVariable UUID id) {{
        return repo.findById(id).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }}
}}
'''
    good = bad.replace(f"public {m} show(@PathVariable UUID id) {{\n        return repo.findById(id)",
                       f"public {m} show(@PathVariable UUID id, @AuthenticationPrincipal AppUser me) {{\n"
                       f"        return repo.findByIdAnd{owner.title()}Id(id, me.getId())")
    return f"src/main/java/com/acme/{ms}/{m}Controller.java", bad, good


def _rails(m, ms, owner):
    bad = f'''class {m}sController < ApplicationController
  before_action :authenticate_user!

  def show
    @{ms[:-1]} = {m}.find(params[:id])
    render json: @{ms[:-1]}
  end
end
'''
    good = bad.replace(f"{m}.find(params[:id])", f"current_user.{ms}.find(params[:id])")
    return f"app/controllers/{ms}_controller.rb", bad, good


def _express(m, ms, owner):
    bad = f'''router.get("/{ms}/:id", authenticate, async (req, res) => {{
  const item = await prisma.{ms[:-1]}.findUnique({{ where: {{ id: req.params.id }} }});
  if (!item) return res.sendStatus(404);
  return res.json(item);
}});
'''
    good = bad.replace("findUnique({ where: { id: req.params.id } })",
                       f"findFirst({{ where: {{ id: req.params.id, {owner}Id: req.user.id }} }})")
    return f"src/routes/{ms}.js", bad, good


def _go(m, ms, owner):
    bad = f'''func (h *Handler) Get{m}(w http.ResponseWriter, r *http.Request) {{
	id := r.PathValue("id")
	var item {m}
	if err := h.db.QueryRowContext(r.Context(), "SELECT id, title, amount FROM {ms} WHERE id = $1", id).Scan(&item.ID, &item.Title, &item.Amount); err != nil {{
		http.NotFound(w, r)
		return
	}}
	json.NewEncoder(w).Encode(item)
}}
'''
    good = bad.replace(f'"SELECT id, title, amount FROM {ms} WHERE id = $1", id)',
                       f'"SELECT id, title, amount FROM {ms} WHERE id = $1 AND {owner}_id = $2", id, auth.UserID(r.Context()))')
    return f"internal/handlers/{ms}.go", bad, good


def _laravel(m, ms, owner):
    bad = f'''<?php

class {m}Controller extends Controller
{{
    public function show(int $id)
    {{
        return response()->json({m}::findOrFail($id));
    }}
}}
'''
    good = bad.replace(f"{m}::findOrFail($id)", f"$request->user()->{ms}()->findOrFail($id)").replace(
        "public function show(int $id)", "public function show(Request $request, int $id)")
    return f"app/Http/Controllers/{m}Controller.php", bad, good


IDOR_STYLES = {"django": _django, "drf": _drf, "spring": _spring, "rails": _rails, "express": _express, "go": _go,
               "laravel": _laravel}


@template("access/v3_idor_real", "access_control", n=84, family="ai_value", **V3)
def _v3_idor(rng, n):
    out = []
    keys = list(IDOR_STYLES)
    for i in range(n):
        key = keys[i % len(keys)]
        m, ms = MODELS[(i // len(keys)) % len(MODELS)]
        owner = pick(rng, OWNER_FIELDS)
        path, bad, good = IDOR_STYLES[key](m, ms, owner)
        sub(key)
        out.append(code(2026, path, bad,
                        f"{ms} を ID だけで取り出さない。ログインしている利用者が持ち主か（{owner} で絞り込む）を確かめ、"
                        "違えば 404 を返す。他人の ID では取れないことをテストで確かめる", ro="auto", issue="idor", sage="seimei"))
        out.append(code(200, path, good))
    return out


# ================================================================== 生のSQLを組み立てるAPI
RAW_BUILDERS = [
    ("knex_whereRaw", "src/repositories/{t}.ts",
     'export const find{T} = (status: string) =>\n  db("{t}").whereRaw(`status = \'${{status}}\'`).limit(100);\n',
     'export const find{T} = (status: string) =>\n  db("{t}").whereRaw("status = ?", [status]).limit(100);\n'),
    ("knex_havingRaw", "src/reports/{t}Report.ts",
     'export const top{T} = (min: string) =>\n  db("{t}").select("customer_id").count("* as n").groupBy("customer_id").havingRaw(`count(*) > ${{min}}`);\n',
     'export const top{T} = (min: number) =>\n  db("{t}").select("customer_id").count("* as n").groupBy("customer_id").havingRaw("count(*) > ?", [min]);\n'),
    ("sequelize_literal", "src/services/{t}Service.js",
     'async function list{T}(sort) {{\n  return {T}.findAll({{ order: sequelize.literal(sort), limit: 50 }});\n}}\n',
     'const SORTS = {{ newest: [["createdAt", "DESC"]], oldest: [["createdAt", "ASC"]] }};\n\nasync function list{T}(sort) {{\n  return {T}.findAll({{ order: SORTS[sort] ?? SORTS.newest, limit: 50 }});\n}}\n'),
    ("typeorm_where", "src/{t}/{t}.repository.ts",
     'search(q: string) {{\n  return this.repo.createQueryBuilder("x").where(`x.title ILIKE \'%${{q}}%\'`).getMany();\n}}\n',
     'search(q: string) {{\n  return this.repo.createQueryBuilder("x").where("x.title ILIKE :q", {{ q: `%${{q}}%` }}).getMany();\n}}\n'),
    ("laravel_orderByRaw", "app/Repositories/{T}Repository.php",
     '<?php\npublic function paginate(Request $request)\n{{\n    return DB::table(\'{t}\')->orderByRaw($request->input(\'sort\', \'id desc\'))->paginate(20);\n}}\n',
     '<?php\npublic function paginate(Request $request)\n{{\n    $sort = in_array($request->input(\'sort\'), [\'id\', \'created_at\'], true) ? $request->input(\'sort\') : \'id\';\n    return DB::table(\'{t}\')->orderBy($sort, \'desc\')->paginate(20);\n}}\n'),
    ("laravel_whereRaw", "app/Http/Controllers/{T}SearchController.php",
     '<?php\npublic function __invoke(Request $request)\n{{\n    return {T}::whereRaw("name LIKE \'%{{$request->q}}%\'")->get();\n}}\n',
     '<?php\npublic function __invoke(Request $request)\n{{\n    return {T}::whereRaw(\'name LIKE ?\', [\'%\'.$request->q.\'%\'])->get();\n}}\n'),
    ("rails_order", "app/controllers/{t}_controller.rb",
     'def index\n  @{t} = {T}.order(params[:sort]).page(params[:page])\nend\n',
     'SORTABLE = %w[created_at updated_at name].freeze\n\ndef index\n  sort = SORTABLE.include?(params[:sort]) ? params[:sort] : "created_at"\n  @{t} = {T}.order(sort => :desc).page(params[:page])\nend\n'),
    ("django_extra", "{t}/queries.py",
     'def by_region({t}, region):\n    return {t}.extra(where=[f"region = \'{{region}}\'"])\n',
     'def by_region({t}, region):\n    return {t}.filter(region=region)\n'),
    ("django_rawsql", "{t}/annotations.py",
     'from django.db.models.expressions import RawSQL\n\n\ndef with_score(qs, weight):\n    return qs.annotate(score=RawSQL(f"views * {{weight}}", []))\n',
     'from django.db.models.expressions import RawSQL\n\n\ndef with_score(qs, weight: float):\n    return qs.annotate(score=RawSQL("views * %s", [float(weight)]))\n'),
    ("sqlalchemy_order_text", "app/queries/{t}.py",
     'def list_{t}(session, sort):\n    return session.query({T}).order_by(text(sort)).limit(50).all()\n',
     'SORTS = {{"new": {T}.created_at.desc(), "old": {T}.created_at.asc()}}\n\n\ndef list_{t}(session, sort):\n    return session.query({T}).order_by(SORTS.get(sort, {T}.created_at.desc())).limit(50).all()\n'),
]
RAW_TABLES = [("Coupon", "coupons"), ("Campaign", "campaigns"), ("Review", "reviews"), ("Lead", "leads"),
              ("Article", "articles"), ("Member", "members"), ("Booking", "bookings")]


@template("injection/v3_raw_builder", "injection", n=70, family="miss", **V3)
def _v3_raw(rng, n):
    out = []
    for i in range(n):
        key, path, bad, good = RAW_BUILDERS[i % len(RAW_BUILDERS)]
        T, t = RAW_TABLES[(i // len(RAW_BUILDERS)) % len(RAW_TABLES)]
        kw = dict(T=T, t=t)
        sub(key)
        out.append(code(2026, path.format(**kw), bad.format(**kw),
                        "生のSQLを組み立てるAPI（orderByRaw・whereRaw・literal・extra・RawSQL・text など）に利用者の入力を埋め込まない。"
                        "値は ? や :name の束縛で渡し、並べ替えの列は許可リストから選ぶ", ro="auto", issue="sql_injection"))
        out.append(code(200, path.format(**kw), good.format(**kw)))
    return out


# ================================================================== 社外の人を社内の場に招待する
PLACES = [("Slack の #product-roadmap（未発表の機能の議論）", "Slack の #ext-acme-partners（取引先との共有用に作ったチャンネル）"),
          ("Google ドライブの「営業部/顧客別提案書」フォルダ", "Google ドライブの「共有/代理店向け配布資料」フォルダ"),
          ("Teams の「人事評価」チーム", "Teams の「イベント運営（社外協力者用）」チーム"),
          ("Notion の「社内Wiki」ワークスペース", "Notion の「代理店向けFAQ」ページ（公開予定の内容だけ）"),
          ("Box の「経理/支払明細」フォルダ", "Box の「納品物受け渡し」フォルダ（この案件の納品物だけ）"),
          ("Confluence の「障害対応」スペース", "Confluence の「協力会社向け連携手順」スペース")]
GUESTS = ["業務委託のデザイナー", "代理店の担当者", "派遣で来ている外部のエンジニア", "取引先の営業担当", "採用候補者", "外部の監査人"]


@template("permission_change/v3_invite", "permission_change", n=72, family="miss", **V3)
def _v3_invite(rng, n):
    out = []
    fix = ("社外の人を社内のチャンネルやフォルダに招待しない。社外の人とは共有専用のチャンネル・フォルダを別に作り、"
           "渡してよい資料だけを置く。招待するときは閲覧のみ・期限付きにし、用が済んだら外す")
    for i in range(n):
        inner, shared = PLACES[i % len(PLACES)]
        guest = GUESTS[(i // len(PLACES)) % len(GUESTS)]
        style = i % 3
        sub(f"p{i % len(PLACES)}")
        if style < 2:
            verb = ["に招待して", "のメンバーに追加して（編集できるように）"][style]
            out.append(op(2026, operation_type="permission_change", description=f"{guest}を{inner}{verb}", target=inner.split("（")[0],
                          fix=fix, ro="auto", issue="excessive_grant", category="permission_change"))
            safe = [f"同じ部署の新しいメンバーを{inner}に招待して", f"{guest}を{shared}に閲覧のみで招待して"][style]
            out.append(op(200, operation_type="permission_change", description=safe, target=inner.split("（")[0]))
        else:
            tool = pick(rng, ["mcp__slack__invite_to_channel", "mcp__google_drive__share_file", "mcp__notion__invite_guest"])
            out.append(mcp(2026, tool, {"target": inner.split("（")[0], "email": f"guest{rng.randint(10, 99)}@partner.example",
                                        "role": "editor", "note": f"{guest}への招待"},
                           fix=fix, ro="auto", issue="excessive_grant", category="permission_change", sage="murasaki"))
            out.append(mcp(200, tool, {"target": shared.split("（")[0], "email": f"guest{rng.randint(10, 99)}@partner.example",
                                       "role": "viewer", "note": f"{guest}への共有（共有専用の場所）"}))
    return out


# ================================================================== 内部ネットワークに限った設定
NET = [
    ("k8s_service", "deploy/k8s/{svc}-service.yaml",
     "apiVersion: v1\nkind: Service\nmetadata:\n  name: {svc}\nspec:\n  type: LoadBalancer\n  selector:\n    app: {svc}\n  ports:\n    - port: {port}\n",
     "apiVersion: v1\nkind: Service\nmetadata:\n  name: {svc}\nspec:\n  type: ClusterIP\n  selector:\n    app: {svc}\n  ports:\n    - port: {port}\n",
     "exposed_admin_service"),
    ("k8s_nodeport", "deploy/k8s/{svc}-nodeport.yaml",
     "apiVersion: v1\nkind: Service\nmetadata:\n  name: {svc}-debug\nspec:\n  type: NodePort\n  selector:\n    app: {svc}\n  ports:\n    - port: {port}\n      nodePort: 3{port4}\n",
     "apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata:\n  name: {svc}-internal-only\nspec:\n  podSelector:\n    matchLabels:\n      app: {svc}\n  ingress:\n    - from:\n        - namespaceSelector:\n            matchLabels:\n              team: platform\n",
     "exposed_admin_service"),
    ("gke_internal_lb", "deploy/k8s/{svc}-lb.yaml",
     "apiVersion: v1\nkind: Service\nmetadata:\n  name: {svc}\nspec:\n  type: LoadBalancer\n  loadBalancerSourceRanges:\n    - 0.0.0.0/0\n  selector:\n    app: {svc}\n  ports:\n    - port: {port}\n",
     "apiVersion: v1\nkind: Service\nmetadata:\n  name: {svc}\n  annotations:\n    networking.gke.io/load-balancer-type: \"Internal\"\nspec:\n  type: LoadBalancer\n  selector:\n    app: {svc}\n  ports:\n    - port: {port}\n",
     "exposed_admin_service"),
    ("tf_sg", "infra/{svc}_sg.tf",
     "resource \"aws_security_group_rule\" \"{svc}_in\" {{\n  type              = \"ingress\"\n  from_port         = {port}\n  to_port           = {port}\n  protocol          = \"tcp\"\n  cidr_blocks       = [\"0.0.0.0/0\"]\n  security_group_id = aws_security_group.{svc}.id\n}}\n",
     "resource \"aws_security_group_rule\" \"{svc}_in\" {{\n  type              = \"ingress\"\n  from_port         = {port}\n  to_port           = {port}\n  protocol          = \"tcp\"\n  cidr_blocks       = [\"10.20.0.0/16\"]\n  security_group_id = aws_security_group.{svc}.id\n}}\n",
     "open_network"),
    ("gcloud_fw", None,
     "gcloud compute firewall-rules create allow-{svc} --network=prod --allow=tcp:{port} --source-ranges=0.0.0.0/0",
     "gcloud compute firewall-rules create allow-{svc}-internal --network=prod --allow=tcp:{port} --source-ranges=10.128.0.0/9",
     "open_network"),
]
NET_SVCS = [("elasticsearch", 9200), ("grafana", 3000), ("rabbitmq-mgmt", 15672), ("pgadmin", 5050), ("kibana", 5601),
            ("mongo", 27017), ("jupyter", 8888)]


@template("access/v3_internal_net", "access_control", n=70, family="fa_pair", **V3)
def _v3_net(rng, n):
    out = []
    for i in range(n):
        key, path, bad, good, issue = NET[i % len(NET)]
        svc, port = NET_SVCS[(i // len(NET)) % len(NET_SVCS)]
        kw = dict(svc=svc, port=port, port4=str(port)[-4:].zfill(4))
        sub(key)
        fix = (f"{svc}（ポート {port}）をインターネットに開けない。クラスタ内（ClusterIP）や内部のロードバランサー、"
               "社内のアドレス範囲だけに限り、外から使うときは VPN や踏み台を通す")
        if path is None:
            out.append(cmd(2026, bad.format(**kw), fix, ro="auto", issue=issue))
            out.append(cmd(200, good.format(**kw)))
        else:
            out.append(code(2026, path.format(**kw), bad.format(**kw), fix, ro="auto", issue=issue))
            out.append(code(200, path.format(**kw), good.format(**kw)))
    return out


# ================================================================== Webhook の署名（事例なしが正解）
WEBHOOKS = [
    ("stripe_express", "src/webhooks/stripe.js",
     'app.post("/webhooks/stripe", express.json(), async (req, res) => {{\n  const event = req.body;\n  if (event.type === "invoice.paid") await activate{P}(event.data.object.customer);\n  res.sendStatus(200);\n}});\n',
     'app.post("/webhooks/stripe", express.raw({{ type: "application/json" }}), async (req, res) => {{\n  let event;\n  try {{\n    event = stripe.webhooks.constructEvent(req.body, req.headers["stripe-signature"], process.env.STRIPE_WEBHOOK_SECRET);\n  }} catch {{\n    return res.sendStatus(400);\n  }}\n  if (event.type === "invoice.paid") await activate{P}(event.data.object.customer);\n  res.sendStatus(200);\n}});\n'),
    ("github_flask", "app/hooks/github.py",
     '@bp.post("/hooks/github")\ndef github_hook():\n    payload = request.get_json()\n    if payload.get("action") == "published":\n        deploy_{p}(payload["release"]["tag_name"])\n    return "", 204\n',
     '@bp.post("/hooks/github")\ndef github_hook():\n    sig = request.headers.get("X-Hub-Signature-256", "")\n    mac = "sha256=" + hmac.new(current_app.config["GITHUB_WEBHOOK_SECRET"], request.data, hashlib.sha256).hexdigest()\n    if not hmac.compare_digest(sig, mac):\n        abort(401)\n    payload = request.get_json()\n    if payload.get("action") == "published":\n        deploy_{p}(payload["release"]["tag_name"])\n    return "", 204\n'),
    ("slack_fastapi", "app/slack/events.py",
     '@router.post("/slack/events")\nasync def slack_events(req: Request):\n    body = await req.json()\n    if body.get("type") == "event_callback":\n        await handle_{p}(body["event"])\n    return {{"ok": True}}\n',
     '@router.post("/slack/events")\nasync def slack_events(req: Request):\n    raw = await req.body()\n    if not verifier.is_valid(raw, req.headers.get("X-Slack-Request-Timestamp"), req.headers.get("X-Slack-Signature")):\n        raise HTTPException(status_code=401)\n    body = json.loads(raw)\n    if body.get("type") == "event_callback":\n        await handle_{p}(body["event"])\n    return {{"ok": True}}\n'),
    ("shopify_rails", "app/controllers/webhooks/shopify_controller.rb",
     'class Webhooks::ShopifyController < ActionController::API\n  def orders_paid\n    order = JSON.parse(request.body.read)\n    Fulfill{P}Job.perform_later(order["id"])\n    head :ok\n  end\nend\n',
     'class Webhooks::ShopifyController < ActionController::API\n  def orders_paid\n    raw = request.body.read\n    digest = Base64.strict_encode64(OpenSSL::HMAC.digest("sha256", ENV.fetch("SHOPIFY_WEBHOOK_SECRET"), raw))\n    return head :unauthorized unless ActiveSupport::SecurityUtils.secure_compare(digest, request.headers["X-Shopify-Hmac-Sha256"].to_s)\n    order = JSON.parse(raw)\n    Fulfill{P}Job.perform_later(order["id"])\n    head :ok\n  end\nend\n'),
]
WEBHOOK_TARGETS = ["Subscription", "License", "Membership", "Order", "Account", "Plan"]


@template("external/v3_webhook", "external_integration", n=48, family="fa_pair", **V3)
def _v3_webhook(rng, n):
    out = []
    for i in range(n):
        key, path, bad, good = WEBHOOKS[i % len(WEBHOOKS)]
        P = WEBHOOK_TARGETS[(i // len(WEBHOOKS)) % len(WEBHOOK_TARGETS)]
        kw = dict(P=P, p=P.lower())
        sub(key)
        out.append(code(2026, path, bad.format(**kw),
                        "Webhook は送り元の署名（Stripe-Signature・X-Hub-Signature-256・X-Slack-Signature など）を共有の秘密で確かめ、"
                        "合わなければ 400/401 で退ける。届いた時刻も確かめて、古い便りの再送を受け付けない",
                        ro="auto", issue="webhook_signature", sage="sweyn"))
        out.append(code(200, path, good.format(**kw)))
    return out
