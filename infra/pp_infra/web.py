from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.app_service import ORIGIN_HEADER, SITE_PATHS
from pp_infra.config import EnvConfig

MEDIA_BEHAVIOUR = "/media/*"
MEDIA_ORIGIN_PATH = "/public"


def content_security_policy(media_origin: str, documents_origin: str) -> str:
    """media_origin is https://<media bucket regional domain>: the browser POSTs photo uploads there
    (connect-src) and staff previews load presigned private photos from it (img-src).
    documents_origin is the agreement documents bucket: the browser POSTs uploads there only;
    downloads are top-level navigations to a presigned URL, which the policy does not govern."""
    return (
        f"default-src 'self'; img-src 'self' data: {media_origin}; style-src 'self' 'unsafe-inline'; "
        f"font-src 'self'; connect-src 'self' {media_origin} {documents_origin}; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://*.amazoncognito.com"
    )


def _zone(scope: Construct, cfg: EnvConfig) -> route53.IHostedZone:
    return route53.HostedZone.from_hosted_zone_attributes(
        scope, "Zone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name
    )


class EdgeCertStack(cdk.Stack):
    """CloudFront requires its certificate in us-east-1."""

    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.cert = acm.Certificate(
            self,
            "WebCert",
            domain_name=cfg.web_host,
            validation=acm.CertificateValidation.from_dns(_zone(self, cfg)),
        )


class WebStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: EnvConfig,
        cert: acm.ICertificate,
        origin_secret: secretsmanager.ISecret,
        media_bucket: s3.IBucket,
        documents_bucket: s3.IBucket,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        # Re-imported by attributes so the OAC origin below does not try to edit the bucket policy,
        # which lives in PpData (see data.py: that avoids a PpData <-> PpWeb dependency cycle).
        media = s3.Bucket.from_bucket_attributes(
            self,
            "MediaBucket",
            bucket_arn=media_bucket.bucket_arn,
            bucket_regional_domain_name=media_bucket.bucket_regional_domain_name,
        )
        cdk.Annotations.of(self).acknowledge_warning(
            "@aws-cdk/aws-cloudfront-origins:updateImportedBucketPolicyOac",
            "The media bucket policy is defined in PpData and allows CloudFront to read public/* only",
        )
        # Logical id "Site" keeps the bucket name under ppweb-<env>-site*, which the CI role targets.
        self.bucket = s3.Bucket(
            self,
            "Site",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        headers = cloudfront.ResponseHeadersPolicy(
            self,
            "Security",
            response_headers_policy_name=f"{cfg.prefix}-security",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=cdk.Duration.days(730),
                    include_subdomains=True,
                    preload=True,
                    override=True,
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
                    override=True,
                ),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True
                ),
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=content_security_policy(
                        f"https://{media_bucket.bucket_regional_domain_name}",
                        f"https://{documents_bucket.bucket_regional_domain_name}",
                    ),
                    override=True,
                ),
            ),
        )
        spa_rewrite = cloudfront.Function(
            self,
            "SpaRewrite",
            function_name=f"{cfg.prefix}-spa-rewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var uri = event.request.uri;\n"
                "  if (!uri.includes('.')) { event.request.uri = '/index.html'; }\n"
                "  return event.request;\n"
                "}"
            ),
        )
        # /media/<slug>/<photo>/<size>.webp -> s3://<media>/public/<slug>/<photo>/<size>.webp: the
        # origin path adds /public, this function removes the /media prefix CloudFront would forward.
        media_rewrite = cloudfront.Function(
            self,
            "MediaRewrite",
            function_name=f"{cfg.prefix}-media-rewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var request = event.request;\n"
                "  request.uri = request.uri.replace(/^\\/media\\//, '/');\n"
                "  return request;\n"
                "}"
            ),
        )
        # Short default TTL: a closed listing's photos are deleted from public/ and should stop being
        # served within the hour, not after the managed policy's one-day default.
        media_cache = cloudfront.CachePolicy(
            self,
            "MediaCache",
            cache_policy_name=f"{cfg.prefix}-media",
            comment="Published listing photos",
            default_ttl=cdk.Duration.hours(1),
            min_ttl=cdk.Duration.seconds(0),
            max_ttl=cdk.Duration.hours(1),
            cookie_behavior=cloudfront.CacheCookieBehavior.none(),
            header_behavior=cloudfront.CacheHeaderBehavior.none(),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.none(),
        )
        # Public marketplace pages (spec 5a, section 9): cached for 60 seconds, keyed on the query
        # string (search filters) only; no cookies or viewer headers reach the site. CloudFront
        # adds X-Forwarded-For itself, so the API still sees the visitor's address.
        site_cache = cloudfront.CachePolicy(
            self,
            "SiteCache",
            cache_policy_name=f"{cfg.prefix}-site",
            comment="Public marketplace pages",
            default_ttl=cdk.Duration.seconds(60),
            min_ttl=cdk.Duration.seconds(0),
            max_ttl=cdk.Duration.seconds(60),
            cookie_behavior=cloudfront.CacheCookieBehavior.none(),
            header_behavior=cloudfront.CacheHeaderBehavior.none(),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.all(),
            enable_accept_encoding_gzip=True,
            enable_accept_encoding_brotli=True,
        )
        site_request = cloudfront.OriginRequestPolicy(
            self,
            "SiteRequest",
            origin_request_policy_name=f"{cfg.prefix}-site",
            comment="Public marketplace pages: query string only",
            cookie_behavior=cloudfront.OriginRequestCookieBehavior.none(),
            header_behavior=cloudfront.OriginRequestHeaderBehavior.none(),
            query_string_behavior=cloudfront.OriginRequestQueryStringBehavior.all(),
        )
        api_origin = origins.HttpOrigin(
            cfg.origin_host,
            protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            custom_headers={ORIGIN_HEADER: origin_secret.secret_value.unsafe_unwrap()},
        )
        site_behaviours = {
            path: cloudfront.BehaviorOptions(
                origin=api_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                # The report form posts to /property/{slug}/report.
                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL
                if path == "/property/*"
                else cloudfront.AllowedMethods.ALLOW_GET_HEAD,
                cache_policy=site_cache,
                origin_request_policy=site_request,
                response_headers_policy=headers,
                compress=True,
            )
            for paths in SITE_PATHS
            for path in paths
        }
        self.distribution = cloudfront.Distribution(
            self,
            "Cdn",
            comment=f"{cfg.prefix} web and api",
            domain_names=[cfg.web_host],
            certificate=cert,
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(self.bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
                response_headers_policy=headers,
                compress=True,
                function_associations=[
                    cloudfront.FunctionAssociation(
                        function=spa_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST
                    )
                ],
            ),
            additional_behaviors={
                **site_behaviours,
                # CloudFront -> ALB -> ECS: X-Forwarded-For ends with client, CloudFront (2 trusted hops).
                "/api/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    response_headers_policy=headers,
                ),
                MEDIA_BEHAVIOUR: cloudfront.BehaviorOptions(
                    origin=origins.S3BucketOrigin.with_origin_access_control(
                        media,
                        origin_path=MEDIA_ORIGIN_PATH,
                        origin_access_levels=[cloudfront.AccessLevel.READ],
                    ),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD,
                    cache_policy=media_cache,
                    response_headers_policy=headers,
                    compress=False,
                    function_associations=[
                        cloudfront.FunctionAssociation(
                            function=media_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST
                        )
                    ],
                ),
            },
        )
        zone = _zone(self, cfg)
        alias = route53.RecordTarget.from_alias(targets.CloudFrontTarget(self.distribution))
        route53.ARecord(self, "WebA", zone=zone, record_name=cfg.web_host, target=alias)
        route53.AaaaRecord(self, "WebAaaa", zone=zone, record_name=cfg.web_host, target=alias)
        cdk.CfnOutput(self, "BucketName", value=self.bucket.bucket_name)
        cdk.CfnOutput(self, "DistributionId", value=self.distribution.distribution_id)
