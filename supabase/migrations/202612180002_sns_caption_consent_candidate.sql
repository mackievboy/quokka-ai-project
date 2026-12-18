-- Candidate after 202612180001 and confirmed-result migrations through 202612110001.
-- Review API/rollout with Backend, Frontend, LLM and Infra before shared application.
BEGIN;
CREATE TABLE sns_publish.caption_consents (
 approval_id uuid PRIMARY KEY REFERENCES sns_publish.approvals(id) ON DELETE RESTRICT,
 caption text NOT NULL CHECK(length(caption) BETWEEN 1 AND 2200 AND length(btrim(caption))>0),
 caption_sha256 text NOT NULL CHECK(caption_sha256=encode(sha256(convert_to(caption,'UTF8')),'hex')),
 carousel_allowed boolean NOT NULL DEFAULT false,
 content_hash text NOT NULL CHECK(content_hash ~ '^[0-9a-f]{64}$'),
 preview_hash text NOT NULL CHECK(preview_hash ~ '^[0-9a-f]{64}$'),
 source_data jsonb NOT NULL CHECK(jsonb_typeof(source_data)='object' AND octet_length(source_data::text)<=65536)
);
ALTER TABLE sns_publish.caption_consents ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.caption_consents FORCE ROW LEVEL SECURITY;
CREATE POLICY caption_consents_admin ON sns_publish.caption_consents TO postgres USING(true) WITH CHECK(true);
CREATE POLICY caption_consents_publisher ON sns_publish.caption_consents FOR SELECT TO quokka_sns_publisher USING(true);
REVOKE ALL ON sns_publish.caption_consents FROM PUBLIC,anon,authenticated,service_role,
 quokka_sns_publisher,quokka_sns_publisher_login,quokka_sns_approver,quokka_sns_approver_login;
GRANT SELECT ON sns_publish.caption_consents TO quokka_sns_publisher;
CREATE TRIGGER caption_consents_immutable BEFORE UPDATE OR DELETE ON sns_publish.caption_consents
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();

-- Private source projection. No request or publishing role can execute this helper.
CREATE FUNCTION sns_publish.caption_source(p_actor uuid,p_store uuid,p_job uuid) RETURNS jsonb
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('store_id',j.store_id,'job_id',j.id,'revision',h.current_revision,
  'sns_attempt',a.attempt,'asset_id',pa.id,'asset_sha256',pa.asset_sha256,
  'source_png_sha256',pa.source_png_sha256,'input_snapshot',j.input_snapshot,
  'post',CASE WHEN w.post_response ? 'content' THEN w.post_response #>> '{content,instagram_caption}'
       ELSE w.post_response->>'post' END,
  'short_post',CASE WHEN w.post_response ? 'content' THEN w.post_response #>> '{content,short_post}'
       ELSE w.post_response->>'short_post' END,
  'region_code',bs.region_code,
  'region_name',(SELECT name FROM public.regions WHERE code=bs.region_code AND is_active),
  'hashtags',coalesce(w.post_response->'content',w.post_response)->'hashtags',
  'valid_until',j.input_snapshot #>> '{session,end_at}')
 FROM public.ad_jobs j
 JOIN public.stores s ON s.id=j.store_id AND s.deleted_at IS NULL
 JOIN public.store_categories category ON category.code=s.category_code AND category.is_active
 JOIN public.business_sessions bs ON bs.id=(j.input_snapshot #>> '{session,id}')::uuid AND bs.store_id=j.store_id
 JOIN public.store_memberships m ON m.store_id=s.id AND m.user_id=p_actor AND m.revoked_at IS NULL
 JOIN ad_execution.heads h ON h.job_id=j.id AND h.store_id=j.store_id
 JOIN ad_execution.workflows w ON (w.store_id,w.job_id,w.revision)=(h.store_id,h.job_id,h.current_revision)
 JOIN ad_execution.runs r ON (r.store_id,r.job_id,r.revision)=(h.store_id,h.job_id,h.current_revision)
 JOIN LATERAL (SELECT x.* FROM ad_execution.attempts x WHERE x.job_id=j.id AND x.store_id=j.store_id
   AND x.revision=h.current_revision AND x.channel='sns' ORDER BY x.attempt DESC LIMIT 1) a ON true
 JOIN sns_publish.publish_assets pa ON (pa.store_id,pa.job_id,pa.revision,pa.sns_attempt)=
   (j.store_id,j.id,h.current_revision,a.attempt)
 WHERE j.id=p_job AND j.store_id=p_store AND h.confirmed_revision=h.current_revision
   AND w.stage='post' AND w.state='succeeded' AND w.post_response IS NOT NULL
   AND NOT r.cancel_requested AND a.state='stored' AND a.dispatch_id=w.post_source_dispatch_id
   AND pa.source_png_sha256=w.post_image_sha256 AND pa.stored_at IS NOT NULL AND pa.revoked_at IS NULL
   AND (j.input_snapshot #>> '{session,end_at}')::timestamptz>clock_timestamp()
   AND bs.deleted_at IS NULL AND bs.status='confirmed' AND NOT bs.is_closed_all AND bs.early_end_at IS NULL
   AND s.name=j.input_snapshot #>> '{store,name}' AND s.category_code=j.input_snapshot #>> '{store,category_code}'
   AND category.name=j.input_snapshot #>> '{store,category_name}'
   AND bs.start_at=(j.input_snapshot #>> '{session,start_at}')::timestamptz
   AND bs.end_at=(j.input_snapshot #>> '{session,end_at}')::timestamptz
   AND bs.place_name IS NOT DISTINCT FROM j.input_snapshot #>> '{session,place_name}'
   AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(j.input_snapshot->'menus') x
    LEFT JOIN public.menus menu ON menu.id=(x->>'id')::uuid AND menu.store_id=j.store_id
    WHERE menu.id IS NULL OR menu.deleted_at IS NOT NULL OR NOT menu.is_selling OR menu.is_sold_out
     OR menu.name IS DISTINCT FROM x->>'name' OR menu.price IS DISTINCT FROM (x->>'price')::integer
     OR menu.currency IS DISTINCT FROM x->>'currency' OR menu.is_sold_out IS DISTINCT FROM (x->>'is_sold_out')::boolean)
   AND EXISTS(SELECT 1 FROM jsonb_array_elements(a.observation->'artifacts') WITH ORDINALITY artifact(value,position)
    JOIN LATERAL jsonb_array_elements(a.storage_receipt) WITH ORDINALITY receipt(value,position)
     ON receipt.position=artifact.position
    WHERE a.observation->>'outcome'='rendered' AND artifact.value->>'name'='sns_final'
     AND artifact.value->>'sha256'=pa.source_png_sha256 AND receipt.value->>'sha256'=pa.source_png_sha256
     AND artifact.value->>'content_type'='image/png' AND receipt.value->>'content_type'='image/png'
     AND artifact.value->'byte_length'=receipt.value->'byte_length'
     AND (receipt.value->>'byte_length')::integer BETWEEN 1 AND 33554432
     AND jsonb_typeof(receipt.value->'verified_at')='string'
     AND starts_with(receipt.value->>'object_key',format('stores/%s/ad-jobs/%s/revisions/%s/sns/%s/',
       p_store,p_job,h.current_revision,a.attempt)))
$$;

CREATE FUNCTION sns_publish.lock_caption_source(p_actor uuid,p_store uuid,p_job uuid) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM id FROM public.stores WHERE id=p_store FOR SHARE;
 PERFORM store_id FROM public.store_memberships WHERE store_id=p_store AND user_id=p_actor FOR SHARE;
 PERFORM id FROM public.ad_jobs WHERE id=p_job AND store_id=p_store FOR SHARE;
 PERFORM b.id FROM public.business_sessions b JOIN public.ad_jobs j
  ON b.id=(j.input_snapshot #>> '{session,id}')::uuid WHERE j.id=p_job FOR SHARE OF b;
 PERFORM m.id FROM public.menus m JOIN public.ad_jobs j ON j.id=p_job
  WHERE m.id IN(SELECT (x->>'id')::uuid FROM jsonb_array_elements(j.input_snapshot->'menus') x)
  ORDER BY m.id FOR SHARE OF m;
 PERFORM c.code FROM public.store_categories c JOIN public.stores s ON s.category_code=c.code
  WHERE s.id=p_store FOR SHARE OF c;
 PERFORM job_id FROM ad_execution.heads WHERE job_id=p_job AND store_id=p_store FOR SHARE;
 PERFORM job_id FROM ad_execution.runs WHERE job_id=p_job AND store_id=p_store
  AND revision=(SELECT current_revision FROM ad_execution.heads WHERE job_id=p_job) FOR SHARE;
 PERFORM job_id FROM ad_execution.workflows WHERE job_id=p_job AND store_id=p_store
  AND revision=(SELECT current_revision FROM ad_execution.heads WHERE job_id=p_job) FOR SHARE;
 PERFORM dispatch_id FROM ad_execution.attempts WHERE job_id=p_job AND store_id=p_store
  AND channel='sns' AND revision=(SELECT current_revision FROM ad_execution.heads WHERE job_id=p_job)
  ORDER BY attempt FOR SHARE;
 PERFORM id FROM sns_publish.publish_assets WHERE job_id=p_job AND store_id=p_store
  AND revision=(SELECT current_revision FROM ad_execution.heads WHERE job_id=p_job) ORDER BY id FOR SHARE;
END $$;

CREATE FUNCTION sns_publish.caption_consent_source(p_store uuid,p_job uuid) RETURNS jsonb
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT CASE WHEN session_user='quokka_sns_approver_login'
  AND current_setting('quokka.publish_asset_store_id',true)=p_store::text
  THEN sns_publish.caption_source(public.quokka_actor_id(),p_store,p_job) END
$$;

CREATE FUNCTION sns_publish.issue_caption_consent(p_account text,p_store uuid,p_job uuid,p_source jsonb,
 p_content text,p_caption text,p_preview_hash text,p_snapshot text,p_carousel_scope boolean) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; current_source jsonb; content jsonb; a sns_publish.approvals;
 c sns_publish.caption_consents; stamp timestamptz; new_id uuid; snapshot_hash text;
BEGIN
 IF session_user<>'quokka_sns_approver_login' OR p_account IS NULL OR p_account !~ '^[0-9]{1,32}$'
  OR current_setting('quokka.publish_asset_store_id',true) IS DISTINCT FROM p_store::text
  OR p_caption IS NULL OR length(p_caption) NOT BETWEEN 1 AND 2200 OR length(btrim(p_caption))=0
  OR p_preview_hash IS NULL OR p_preview_hash !~ '^[0-9a-f]{64}$'
  OR p_carousel_scope IS NULL
  OR p_content IS NULL OR octet_length(p_content)>16384
  OR p_snapshot IS NULL OR octet_length(p_snapshot)>32768 THEN
  RETURN jsonb_build_object('error','NOT_AUTHORIZED');
 END IF;
 actor:=public.quokka_actor_id();
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_publish:'||p_account,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_source:'||p_account||':'||p_job::text,0));
 PERFORM sns_publish.lock_caption_source(actor,p_store,p_job);
 current_source:=sns_publish.caption_consent_source(p_store,p_job);
 IF current_source IS NULL THEN RETURN jsonb_build_object('error','NOT_AUTHORIZED'); END IF;
 IF current_source IS DISTINCT FROM p_source OR p_snapshot::jsonb IS DISTINCT FROM current_source->'input_snapshot' THEN
  RETURN jsonb_build_object('error','INPUT_CHANGED');
 END IF;
 content:=p_content::jsonb;
 IF jsonb_typeof(content) IS DISTINCT FROM 'object'
  OR content - ARRAY['name','place','start_at','end_at','post','hashtags'] <> '{}'::jsonb
  OR NOT content ?& ARRAY['name','place','start_at','end_at','post','hashtags']
  OR content->>'name' IS DISTINCT FROM current_source #>> '{input_snapshot,store,name}'
  OR content->>'place' IS DISTINCT FROM current_source #>> '{input_snapshot,session,place_name}'
  OR (content->>'start_at')::timestamptz IS DISTINCT FROM (current_source #>> '{input_snapshot,session,start_at}')::timestamptz
  OR (content->>'end_at')::timestamptz IS DISTINCT FROM (current_source #>> '{input_snapshot,session,end_at}')::timestamptz
  OR content->>'post' IS DISTINCT FROM current_source->>'post'
  OR content->'hashtags' IS DISTINCT FROM current_source->'hashtags' THEN
  RETURN jsonb_build_object('error','INPUT_CHANGED');
 END IF;
 stamp:=clock_timestamp();
 snapshot_hash:=encode(sha256(convert_to(p_snapshot,'UTF8')),'hex');
 SELECT * INTO a FROM sns_publish.approvals WHERE account_id=p_account AND job_id=p_job
  AND revision=(current_source->>'revision')::integer AND sns_attempt=(current_source->>'sns_attempt')::integer
  AND revoked_at IS NULL FOR UPDATE;
 IF a.id IS NOT NULL THEN
  SELECT * INTO c FROM sns_publish.caption_consents WHERE approval_id=a.id;
  IF a.approved_by IS DISTINCT FROM actor OR c.caption IS DISTINCT FROM p_caption
   OR c.source_data IS DISTINCT FROM current_source OR c.preview_hash IS DISTINCT FROM p_preview_hash
   OR c.carousel_allowed IS DISTINCT FROM (p_carousel_scope
      AND nullif(btrim(current_source->>'short_post'),'') IS NOT NULL
      AND nullif(current_source->>'region_code','') IS NOT NULL
      AND nullif(current_source->>'region_name','') IS NOT NULL) THEN
   RETURN jsonb_build_object('error','INPUT_CHANGED');
  END IF;
  IF a.valid_until<=stamp THEN RETURN jsonb_build_object('error','EXPIRED'); END IF;
 ELSE
  IF EXISTS(SELECT 1 FROM sns_publish.preparations p WHERE p.account_id=p_account AND p.input_data @>
    jsonb_build_object('items',jsonb_build_array(jsonb_build_object('job_id',p_job::text,
     'revision',(current_source->>'revision')::integer,'sns_attempt',(current_source->>'sns_attempt')::integer))))
   OR EXISTS(SELECT 1 FROM sns_publish.items i WHERE i.account_id=p_account AND i.job_id=p_job
    AND i.revision=(current_source->>'revision')::integer AND i.sns_attempt=(current_source->>'sns_attempt')::integer) THEN
   RETURN jsonb_build_object('error','PREPARATION_RESTART_FORBIDDEN');
  END IF;
  new_id:=gen_random_uuid();
  INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,
   asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,approved_at,valid_until)
  VALUES(new_id,p_account,p_store,p_job,(current_source->>'revision')::integer,
   (current_source->>'sns_attempt')::integer,(current_source->>'asset_id')::uuid,
   current_source->>'asset_sha256',current_source->>'source_png_sha256',snapshot_hash,actor,stamp,
   (current_source->>'valid_until')::timestamptz) RETURNING * INTO a;
  INSERT INTO sns_publish.caption_consents(approval_id,caption,caption_sha256,carousel_allowed,content_hash,preview_hash,source_data)
   VALUES(a.id,p_caption,encode(sha256(convert_to(p_caption,'UTF8')),'hex'),
     p_carousel_scope AND nullif(btrim(current_source->>'short_post'),'') IS NOT NULL
      AND nullif(current_source->>'region_code','') IS NOT NULL
      AND nullif(current_source->>'region_name','') IS NOT NULL,
     encode(sha256(convert_to(p_content,'UTF8')),'hex'),p_preview_hash,current_source);
 END IF;
 RETURN jsonb_build_object('approval_id',a.id,'caption_sha256',encode(sha256(convert_to(p_caption,'UTF8')),'hex'),
  'preview_hash',p_preview_hash,'valid_until',a.valid_until);
END $$;

CREATE FUNCTION sns_publish.caption_consent_is_current(p_approval uuid) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a sns_publish.approvals; source jsonb;
BEGIN
 IF session_user<>'quokka_sns_publisher_login' THEN RETURN false; END IF;
 SELECT * INTO a FROM sns_publish.approvals WHERE id=p_approval;
 IF a.id IS NULL OR a.revoked_at IS NOT NULL OR a.valid_until<=clock_timestamp() THEN RETURN false; END IF;
 PERFORM sns_publish.lock_caption_source(a.approved_by,a.store_id,a.job_id);
 source:=sns_publish.caption_source(a.approved_by,a.store_id,a.job_id);
 RETURN source IS NOT NULL AND EXISTS(SELECT 1 FROM sns_publish.caption_consents c
  WHERE c.approval_id=a.id AND c.source_data=source);
END $$;

REVOKE ALL ON FUNCTION sns_publish.caption_source(uuid,uuid,uuid),
 sns_publish.lock_caption_source(uuid,uuid,uuid),sns_publish.caption_consent_source(uuid,uuid),
 sns_publish.issue_caption_consent(text,uuid,uuid,jsonb,text,text,text,text,boolean),
 sns_publish.caption_consent_is_current(uuid)
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login,
 quokka_sns_approver,quokka_sns_approver_login;
GRANT EXECUTE ON FUNCTION sns_publish.caption_consent_source(uuid,uuid),
 sns_publish.issue_caption_consent(text,uuid,uuid,jsonb,text,text,text,text,boolean) TO quokka_sns_approver;
GRANT EXECUTE ON FUNCTION sns_publish.caption_consent_is_current(uuid) TO quokka_sns_publisher;
COMMIT;
