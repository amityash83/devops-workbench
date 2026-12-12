---
name: cert-renewal
description: Create, renew, check or import TLS certificates for the user's load balancers in AWS Certificate Manager (the hosts listed in ~/.config/workbench/context.md and PUBLIC_HOST_<env> in config.env). Use whenever the user mentions a certificate expiring, a PKI or certificate-portal request, a CSR, PFX/PEM/key files, importing into ACM, a certificate chain or intermediate, a certificate expiry alarm, or a certificate renewal ticket.
---

# Certificate renewal

First read `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`) → **Certificates**: which hosts, which
type, who renews them, edge vs origin, the request/download process and its history. Profile and region come
from config.env. Never print, paste or store private keys; the user handles key files on their machine.
Read-only checks are fine; imports into ACM are the user's to run (give commands).

## Which certificates, who renews them

Use the table in the context. In general:

| Type | Renews by itself? |
|---|---|
| `IMPORTED` (from an external CA / certificate portal) | **No** — request + import by hand |
| `AMAZON_ISSUED` (DNS-validated) | Yes, ~60 days before expiry, if DNS validation still works and it is in use |
| `PRIVATE` (Private CA) | Yes, if the CA is active and shared (RAM) |

**Behind a CDN/WAF there are two certificates per public host.** Browsers get the **edge** certificate from the
CDN/WAF (check with `openssl s_client -connect <host>:443`); the one in ACM is only the **origin** certificate
(CDN → ALB). A renewal ticket may be about either — check which one before acting or writing to Jira.

## Check what's in ACM (start here)

```bash
cert-import list            # imported public hosts: expiry, chain check
aws acm list-certificates --profile <profile> --region <region> \
  --includes keyTypes=RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1 \
  --query 'CertificateSummaryList[].[DomainName,Type,Status,NotAfter,InUse,CertificateArn]' --output text
```
Chain check (public data, safe): `get-certificate` → `Certificate` and `CertificateChain`; split the chain into
certificates and compare SHA-256 fingerprints with the leaf. **The chain must hold the intermediate(s), never the
server certificate itself** (chain = leaf twice makes the origin fail `openssl verify`, code 21).
`openssl verify -untrusted chain.pem leaf.pem` must say OK.

## Renewal / new certificate (imported)

0. Use `cert-import <env> <bundle>` (checks; `--import` to import; `cert-import guide` for the walk-through).
   Follow the process and download layout in the context. Typical bundle: leaf, intermediate, root, then an
   ENCRYPTED PRIVATE KEY, plus a password file. Split: cert #1 → leaf, cert #2 → chain (no root);
   key → `openssl pkey -in 1.chain.pem -passin file:<pwfile> -out x.key` (user runs it, never Claude). Check the
   serial equals the one in ACM before importing over the ARN. Afterwards: folder 700, files 600, password file shredded.
1. If a new request is needed: raise it as the context describes; record the request number on the Jira ticket
   (see jira-update).
2. If a CSR is needed (subject from the context):
   ```bash
   openssl req -new -newkey rsa:2048 -nodes -keyout <host>.key -out <host>.csr \
     -subj "/C=<country>/O=<organisation>/CN=<host>" -addext "subjectAltName=DNS:<host>"
   ```
3. Files to PEM: `.pfx` → `openssl pkcs12 -in x.pfx -nocerts -nodes -out x.key` / `-clcerts -nokeys -out x.crt` /
   `-cacerts -nokeys -out x-chain.crt` (add `-legacy` on OpenSSL 3 if needed). Encrypted key →
   `openssl pkey -in enc.key -out x.key`. One PEM with the full chain → first cert is the leaf, the rest the chain.
4. Missing intermediate: `openssl x509 -in x.crt -noout -ext authorityInfoAccess` → fetch the "CA Issuers" URI,
   `openssl x509 -inform DER -in int.der -out x-chain.crt`.
5. Verify before import: SAN/expiry (`openssl x509 -noout -subject -issuer -dates -ext subjectAltName`), key matches
   (`x509 -pubkey | sha256` = `pkey -pubout | sha256`), `openssl verify -untrusted x-chain.crt x.crt` → OK.
6. Import — **renewal: over the existing ARN** (no Terraform change, ALB picks it up):
   ```bash
   aws acm import-certificate --profile <profile> --region <region> [--certificate-arn <arn>] \
     --certificate fileb://x.crt --private-key fileb://x.key --certificate-chain fileb://x-chain.crt
   ```
   A brand-new certificate gets a new ARN: then the ALB stack's `certificate_arns` (tfvars) needs a PR.
7. Check: `describe-certificate` → new `NotAfter`, `ISSUED`, `InUseBy` the right ALB; re-run the chain check.
   Then the user deletes the key file (`shred -u x.key`).

## AWS-issued or private renewal failed

`describe-certificate --query 'Certificate.[RenewalSummary,DomainValidationOptions,InUseBy]'`: restore the DNS
validation CNAME (AWS-issued), or check the Private CA status and RAM share (private). An unused certificate
(`InUseBy` empty) is not renewed by ACM.

## Answer format

The certificate(s) as a small table (domain, type, expiry, days left, chain OK?), then the exact next steps for
the user, then what will change (ALB, Terraform or nothing).
