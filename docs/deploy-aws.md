# Deploying to AWS

The page is static files in S3. The API is a Lambda function. CloudFront sits in front of
both, so the visitor sees one HTTPS address and the page calls the API on the same domain.

```
                                ┌── /*      ─► S3 bucket: the Next.js page (web/out/)
visitor ─► CloudFront (HTTPS) ──┤
                                └── /api/*  ─► Lambda Function URL ─► Lambda (container image from ECR)
                                                                        ├─► DeepSeek API
                                                                        └─► Neon Postgres (eu-central-1)
```

| Piece | What it does | Cost at demo traffic |
|---|---|---|
| **ECR** (container registry) | Stores the API's image (~1.3 GB) | ~$0.10 per GB per month |
| **Lambda** | Runs the API when a request comes in; nothing runs in between | Free tier: 400,000 GB-seconds a month, ~16,000 questions at 3 GB × 8 s |
| **Function URL** | The Lambda function's own HTTPS address. Only CloudFront may call it | Free |
| **S3** | Stores the page's files | Cents |
| **CloudFront** | One HTTPS address for both, cached near the visitor | Free tier: 1 TB a month |
| **CloudWatch Logs** | The API's logs | Cents, if you set a retention |

**No API Gateway.** Its HTTP APIs stop every request after 30 seconds, and an answer with
thinking can take longer. CloudFront plus a Function URL does the same job here: HTTPS,
routing `/api/*`, and blocking direct access.

**Region: eu-central-1 (Frankfurt), for everything regional.** The Neon database is there,
and each question makes a few database calls. CloudFront is global and has no region.

All commands below run from the repo root. Set these once per terminal:

```bash
export AWS_REGION=eu-central-1
export ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export REPO=income-tax-api FUNCTION=income-tax-api
export IMAGE=${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${REPO}:latest   # braces: zsh reads "$REPO:l..." as a modifier
export BUCKET=income-tax-web-$ACCOUNT_ID   # S3 bucket names are global; the account id keeps it unique
```

---

## 0. Before you start

1. **Root user:** in the AWS console, turn on MFA for the root user, then stop using it. Your
   CLI already signs in as the IAM user `aiengineer`, which is right. That user needs
   permissions for ECR, Lambda, S3, CloudFront, CloudWatch and IAM (Lambda creates a role).
   `AdministratorAccess` is the simple choice for a personal account.
2. **Budget alert:** Billing and Cost Management → Budgets → Create budget → "Monthly cost
   budget", e.g. $5, with your email. You get an email before any surprise.
3. **Region:** in the console, pick **Europe (Frankfurt) eu-central-1** at the top right
   whenever you create Lambda, ECR or S3 things.

## 1. Build the API image and push it to ECR

The [Dockerfile](../Dockerfile) builds the API with the models and both indexes inside. AWS
Lambda Web Adapter (an AWS tool) lets Lambda run the FastAPI app as an ordinary web server.

```bash
# Once: a private registry for the image
aws ecr create-repository --repository-name $REPO --region $AWS_REGION

# Every deploy: log in (valid 12 hours), build, push
aws ecr get-login-password --region $AWS_REGION \
  | docker login --username AWS --password-stdin $ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com
docker build --platform linux/arm64 --provenance=false -t $IMAGE .
docker push $IMAGE
```

- `--platform linux/arm64`: Lambda's Graviton (ARM) processors are ~20% cheaper, and your Mac
  builds ARM natively.
- `--provenance=false`: without it, Docker adds an extra manifest that Lambda rejects.

The first push uploads ~1.3 GB; later ones only the changed layers.

*Optional:* ECR → your repository → Lifecycle policy → keep the last 3 images, so old ones
don't pile up.

**Test the image locally first** (optional, but this is how it was checked). It runs with a
read-only filesystem, like Lambda:

```bash
docker run --rm --read-only --tmpfs /tmp:size=600m,exec -p 8780:8000 \
  --env-file .env -e DATABASE_URL= income-tax-api   # or $IMAGE
curl localhost:8780/api/config
```

## 2. Create the Lambda function

Console → Lambda → **Create function**:

1. **Container image**. Name: `income-tax-api`. Container image URI: **Browse images** →
   `income-tax-api` → `latest`. Architecture: **arm64**, which must match the image. The
   default, x86_64, fails on every request with `Extension.LaunchError`. To fix it later:
   `aws lambda update-function-code --function-name $FUNCTION --image-uri $IMAGE --architectures arm64`.
   Create.
2. **Configuration → General configuration → Edit**:
   - Memory: **3008 MB**. CPU grows with memory, and the search models are CPU-heavy.
   - Timeout: **1 min**. An answer takes ~5–20 s; CloudFront will also wait 60 s.
   - Ephemeral storage: leave **512 MB** (the index copied to /tmp is 56 MB).
3. **Configuration → Environment variables → Edit**. Copy these from your `.env`:
   - `LLM_API_KEY`
   - `LLM_MODEL`
   - `LLM_EXPAND_MODEL` (if set)
   - `LLM_REASONING_EFFORT`
   - `DATABASE_URL` (Neon's pooled URL)
   - optionally the `LANGSMITH_*` ones

   Do **not** set `DEV_MODE`: it turns off the question limits.
4. **Configuration → Function URL → Create function URL**. Auth type: **NONE** for now, so
   you can test it with curl. Step 4 switches it to **AWS_IAM**. Invoke mode:
   **RESPONSE_STREAM**, so answers stream to the page as they're written. It must match
   `AWS_LWA_INVOKE_MODE` in the Dockerfile. Leave CORS off. Copy the URL.
   A public URL needs two permissions for everyone (`*`): `lambda:InvokeFunctionUrl` and
   `lambda:InvokeFunction`. If the console warns that they're missing, add them under
   Configuration → Permissions → Resource-based policy. Without them, curl gets a 403.

Test it (the first call is a cold start: a few seconds):

```bash
FURL=https://<id>.lambda-url.eu-central-1.on.aws   # yours, without a trailing slash
curl $FURL/api/config
curl -X POST $FURL/api/ask -H 'Content-Type: application/json' \
  -d '{"question": "What is the standard deduction?", "thread_id": "aws-test-0001"}'
```

If something fails: Monitor → **View CloudWatch logs**, or in the terminal
`aws logs tail /aws/lambda/$FUNCTION --since 30m`. Set the log group's retention to 2 weeks
while you're there (Actions → Edit retention). The default is to keep logs forever.

## 3. Upload the page to S3

1. Console → S3 → **Create bucket**. Name: the value of `$BUCKET` (`echo $BUCKET`). Region:
   eu-central-1. Keep **Block all public access** on: only CloudFront will read it.
2. Build and upload:

```bash
(cd web && npm ci && npm run build)          # writes web/out/
aws s3 sync web/out/ s3://$BUCKET --delete   # --delete removes files that are no longer built
```

## 4. Create the CloudFront distribution

Console → CloudFront → **Create distribution**. Screens change over time, so look for these
settings by name. If it asks for a pricing plan, the free plan or pay-as-you-go are both
fine for a demo.

**Origin 1: the page (S3)**
- Origin type: **Amazon S3**, picked with **Browse S3**. Don't type the bucket's address as
  a custom origin ("Other"): CloudFront then reads it like a public website, and the private
  bucket answers 403. On the review page you should see an S3 origin with **Grant CloudFront
  access to origin: Yes**. With that on, the newer wizard creates the origin access control
  and the bucket policy itself, so you can skip the OAC and bucket policy steps below. Set
  the default root object, price class and default behavior afterwards, in the distribution's
  settings.
- Origin domain: your bucket, `income-tax-web-….s3.eu-central-1.amazonaws.com`.
- Origin access: **Origin access control settings** → Create new OAC (signing: "Sign
  requests") → Create.
- Default cache behavior:
  - Viewer protocol policy: **Redirect HTTP to HTTPS**.
  - Allowed methods: GET, HEAD.
  - Cache policy: **CachingOptimized**.
- Settings:
  - Default root object: `index.html`.
  - Price class: one that includes India, e.g. "North America, Europe, Asia, Middle East and
    Africa", since most visitors are likely there.
- Create. CloudFront then shows a banner with a **bucket policy**: copy it, and paste it in
  S3 → your bucket → Permissions → Bucket policy. Without it, S3 refuses CloudFront.

**Origin 2: the API (Lambda)**. Distribution → Origins → **Create origin**:
- Origin domain: your Function URL's host, e.g. `<id>.lambda-url.eu-central-1.on.aws` (no
  `https://`, no slash). The console may offer it in the list.
- Protocol: HTTPS only.
- Origin access control: Create new OAC → origin type **Lambda**, "Sign requests".
- Response timeout: **60** seconds (the default 30 could cut off a slow answer).

**Behavior for the API**. Behaviors → **Create behavior**:
- Path pattern: `/api/*`. Origin: the Lambda origin.
- Viewer protocol policy: Redirect HTTP to HTTPS.
- Allowed methods: **GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE**.
- Cache policy: **CachingDisabled**. Every answer is different.
- Origin request policy: **AllViewerExceptHostHeader**. This forwards the request headers,
  including the visitor's IP (`CloudFront-Viewer-Address`), which the question limit uses.
  It drops `Host`, which a Function URL must not receive.

**Let only CloudFront call the function.** Copy your distribution's ID from the CloudFront
console (14 characters, starting with E), then:

```bash
export DIST_ID=PASTE_YOUR_DISTRIBUTION_ID
echo $DIST_ID   # check: your real ID, not the line above
aws lambda add-permission --function-name $FUNCTION --region $AWS_REGION \
  --statement-id cloudfront-url --action lambda:InvokeFunctionUrl \
  --principal cloudfront.amazonaws.com --function-url-auth-type AWS_IAM \
  --source-arn arn:aws:cloudfront::${ACCOUNT_ID}:distribution/${DIST_ID}
aws lambda add-permission --function-name $FUNCTION --region $AWS_REGION \
  --statement-id cloudfront-invoke --action lambda:InvokeFunction \
  --principal cloudfront.amazonaws.com \
  --source-arn arn:aws:cloudfront::${ACCOUNT_ID}:distribution/${DIST_ID}
```

Then Lambda → Configuration → Function URL → Edit → Auth type: **AWS_IAM**. Under
Configuration → Permissions → Resource-based policy, check what's left: only the two
statements just added, with principal `cloudfront.amazonaws.com` and your distribution's ID
in `AWS:SourceArn`. Delete any statement with principal `*`. Those are the public
permissions from step 2, which let anyone call the URL, and the console may already have
removed them. Now `curl $FURL/api/config` gets a 403: good. Only
CloudFront can reach the API, so the visitor-IP header can be trusted.

**Why the page sends `x-amz-content-sha256`:** CloudFront signs each API request for the
page. For a POST, AWS needs the body's SHA-256 hash in that header, so
[web/lib/api.ts](../web/lib/api.ts) adds it.

## 5. Try it

Wait until the distribution's status is no longer "Deploying" (a few minutes). Then open
`https://<id>.cloudfront.net`:

1. Ask a question.
2. Ask a follow-up.
3. Reload the page: the chat should come back.

```bash
curl https://<id>.cloudfront.net/api/config   # through CloudFront: works
curl $FURL/api/config                         # directly: 403
```

If the page loads but questions fail, check the Lambda logs. A 403 from CloudFront on
`/api/*` usually means a missing permission or OAC setting from step 4.

## 6. Deploying changes

```bash
# API: build, push, point Lambda at the new image
docker build --platform linux/arm64 --provenance=false -t $IMAGE . && docker push $IMAGE
aws lambda update-function-code --function-name $FUNCTION --image-uri $IMAGE --region $AWS_REGION

# Page: build, upload, tell CloudFront to drop its cached copies
(cd web && npm run build) && aws s3 sync web/out/ s3://$BUCKET --delete
aws cloudfront create-invalidation --distribution-id $DIST_ID --paths "/*"
```

## 7. After it works

- **Retire the Streamlit app:** remove `app/`, its tests and the `streamlit` package. That also
  drops ~265 MB from the image.
- **Neon:** drop the old LangGraph tables (see the README).
- **Later, if you want:**
  - A custom domain: a certificate in ACM, which must be in **us-east-1** for CloudFront, plus
    a DNS record.
  - Deploys from GitHub Actions: AWS access through OIDC, no stored keys.
  - AWS WAF rate limiting in front of CloudFront: extra protection, but it costs a few dollars
    a month.

## What to expect

- **Cold start:** after a quiet spell, the first request starts a new Lambda instance, which
  loads the image and the models. Right after a new image is deployed, the first cold starts
  are much slower (20–60 s, sometimes a timeout or a 500), because Lambda reads the image's
  files on demand until it has cached them. They get faster within minutes.
- **Answer time:** with reranking on, most of an answer's time on Lambda is the reranker
  (~20 s at 3008 MB, against ~4 s with it off), because it runs on 1–2 virtual CPUs. More
  memory brings more CPUs, up to 6 at 10,240 MB.
- **Concurrency:** each instance answers one request at a time. Lambda starts more when
  visitors arrive together, each with its own cold start.
- **Secrets:** `LLM_API_KEY` and `DATABASE_URL` are Lambda environment variables, encrypted at
  rest and visible to whoever can open the function in your account. Fine for a personal
  account.
