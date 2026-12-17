-- Candidate after 202612170005. No HTTP contract, approval issuance or live activation.
-- Keep publisher table/column/function privileges exactly unchanged.
BEGIN;
CREATE TABLE sns_publish.approval_endings (
 approval_id uuid PRIMARY KEY REFERENCES sns_publish.approvals(id) ON DELETE RESTRICT,
 kind text NOT NULL CHECK(kind IN ('revoked','expired')),
 ended_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 ended_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE sns_publish.approval_endings ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.approval_endings FORCE ROW LEVEL SECURITY;
CREATE POLICY sns_approval_endings_system ON sns_publish.approval_endings TO postgres
 USING(true) WITH CHECK(true);
REVOKE ALL ON sns_publish.approval_endings FROM PUBLIC,anon,authenticated,service_role,
 quokka_sns_publisher,quokka_sns_publisher_login,quokka_sns_approver,quokka_sns_approver_login;
CREATE TRIGGER sns_approval_ending_immutable BEFORE UPDATE OR DELETE ON sns_publish.approval_endings
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();

-- Private implementation helpers. Never grant these to a request login.
CREATE FUNCTION sns_publish.owner_approval(p_account text,p_store uuid,p_job uuid,p_approval uuid)
 RETURNS sns_publish.approvals LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a sns_publish.approvals; actor uuid;
BEGIN
 IF session_user<>'quokka_sns_approver_login' THEN
  RAISE EXCEPTION 'SNS_APPROVAL_NOT_FOUND' USING ERRCODE='42501';
 END IF;
 actor:=public.quokka_actor_id();
 SELECT x.* INTO a FROM sns_publish.approvals x
 JOIN public.ad_jobs j ON j.id=x.job_id AND j.store_id=x.store_id
 JOIN public.stores s ON s.id=j.store_id
 JOIN public.store_memberships m ON m.store_id=s.id AND m.user_id=actor
 WHERE x.id=p_approval AND x.account_id=p_account AND x.store_id=p_store AND x.job_id=p_job
   AND x.approved_by=actor AND x.approved_at<=clock_timestamp()
   AND m.revoked_at IS NULL AND s.deleted_at IS NULL;
 IF a.id IS NULL THEN
  RAISE EXCEPTION 'SNS_APPROVAL_NOT_FOUND' USING ERRCODE='42501';
 END IF;
 RETURN a;
END $$;

CREATE FUNCTION sns_publish.approval_lifecycle_view(a sns_publish.approvals)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE e sns_publish.approval_endings; r sns_publish.requests; p sns_publish.preparations;
 started boolean; publication_state text; denial text; approval_state text;
BEGIN
 SELECT * INTO e FROM sns_publish.approval_endings WHERE approval_id=a.id;
 SELECT x.* INTO r FROM sns_publish.requests x JOIN sns_publish.items i ON i.request_id=x.id
 WHERE i.approval_id=a.id AND x.account_id=a.account_id ORDER BY x.created_at DESC LIMIT 1;
 SELECT x.* INTO p FROM sns_publish.preparations x WHERE x.account_id=a.account_id
   AND x.input_data @> jsonb_build_object('items',jsonb_build_array(jsonb_build_object('approval_id',a.id::text)))
 ORDER BY x.created_at DESC,x.attempt DESC LIMIT 1;
 started:=p.request_id IS NOT NULL OR r.id IS NOT NULL;
 publication_state:=coalesce(r.state,CASE WHEN p.state='running' THEN 'preparing'
   WHEN p.state='unknown' OR p.outcome IN ('unknown','prepared') THEN 'unknown'
   WHEN p.request_id IS NOT NULL THEN 'failed' ELSE 'not_started' END);
 denial:=CASE WHEN publication_state IN ('sending','unknown','published_id_unknown','published')
   THEN 'APPROVAL_REVOKE_'||upper(publication_state)
   WHEN publication_state='preparing' THEN 'PREPARATION_IN_PROGRESS' ELSE NULL END;
 approval_state:=coalesce(e.kind,CASE WHEN a.revoked_at IS NOT NULL THEN 'revoked'
   WHEN a.valid_until<=clock_timestamp() THEN 'expired' ELSE 'active' END);
 RETURN jsonb_build_object('approval_id',a.id,'account_id',a.account_id,'store_id',a.store_id,
   'job_id',a.job_id,'revision',a.revision,'sns_attempt',a.sns_attempt,
   'asset_id',a.asset_id,'asset_sha256',a.asset_sha256,'source_png_sha256',a.source_png_sha256,
   'approved_at',a.approved_at,'valid_until',a.valid_until,'approval_state',approval_state,
   'ended_at',coalesce(e.ended_at,a.revoked_at),'prepare_started',started,
   'publication_state',publication_state,'request_id',coalesce(r.id,p.request_id),
   'media_id',r.media_id,'revoke_allowed',denial IS NULL AND approval_state='active',
   'revoke_block_reason',denial);
END $$;

CREATE FUNCTION sns_publish.get_owner_approval(p_account text,p_store uuid,p_job uuid,p_approval uuid)
 RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT sns_publish.approval_lifecycle_view(sns_publish.owner_approval(p_account,p_store,p_job,p_approval))
$$;

CREATE FUNCTION sns_publish.end_owner_approval(p_account text,p_store uuid,p_job uuid,p_approval uuid,p_kind text)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a sns_publish.approvals; view jsonb; stamp timestamptz; prior text;
BEGIN
 -- Authenticate and scope before locking; repeat after membership locks below.
 a:=sns_publish.owner_approval(p_account,p_store,p_job,p_approval);
 IF p_kind IS NULL OR p_kind NOT IN ('revoked','expired') THEN
  RAISE EXCEPTION 'SNS_APPROVAL_ACTION_REJECTED' USING ERRCODE='22023';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_publish:'||p_account,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_source:'||p_account||':'||p_job::text,0));
 SELECT * INTO a FROM sns_publish.approvals WHERE id=p_approval FOR UPDATE;
 PERFORM id FROM public.stores WHERE id=p_store FOR SHARE;
 PERFORM store_id FROM public.store_memberships
   WHERE store_id=p_store AND user_id=public.quokka_actor_id() FOR SHARE;
 PERFORM id FROM public.ad_jobs WHERE id=p_job AND store_id=p_store FOR SHARE;
 a:=sns_publish.owner_approval(p_account,p_store,p_job,p_approval);
 view:=sns_publish.approval_lifecycle_view(a);
 SELECT kind INTO prior FROM sns_publish.approval_endings WHERE approval_id=a.id;
 IF prior=p_kind THEN RETURN jsonb_build_object('ok',true,'approval',view); END IF;
 IF a.revoked_at IS NOT NULL THEN
  RETURN jsonb_build_object('ok',false,'code','APPROVAL_ALREADY_ENDED','approval',view);
 END IF;
 IF view->>'revoke_block_reason' IS NOT NULL THEN
  RETURN jsonb_build_object('ok',false,'code',view->>'revoke_block_reason','approval',view);
 END IF;
 stamp:=clock_timestamp();
 IF p_kind='expired' AND a.valid_until>stamp THEN
  RETURN jsonb_build_object('ok',false,'code','APPROVAL_NOT_EXPIRED','approval',view);
 END IF;
 IF p_kind='revoked' AND a.valid_until<=stamp THEN
  RETURN jsonb_build_object('ok',false,'code','APPROVAL_EXPIRED','approval',view);
 END IF;
 -- revoked_at closes the existing publisher grant and partial unique slot.
 -- The append-only ending distinguishes expiry from a user's revocation.
 UPDATE sns_publish.approvals SET revoked_at=stamp WHERE id=a.id RETURNING * INTO a;
 INSERT INTO sns_publish.approval_endings(approval_id,kind,ended_by,ended_at)
   VALUES(a.id,p_kind,public.quokka_actor_id(),stamp);
 RETURN jsonb_build_object('ok',true,'approval',sns_publish.approval_lifecycle_view(a));
END $$;

REVOKE ALL ON FUNCTION sns_publish.owner_approval(text,uuid,uuid,uuid),
 sns_publish.approval_lifecycle_view(sns_publish.approvals),
 sns_publish.get_owner_approval(text,uuid,uuid,uuid),
 sns_publish.end_owner_approval(text,uuid,uuid,uuid,text)
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login,
 quokka_sns_approver,quokka_sns_approver_login;
GRANT EXECUTE ON FUNCTION sns_publish.get_owner_approval(text,uuid,uuid,uuid),
 sns_publish.end_owner_approval(text,uuid,uuid,uuid,text) TO quokka_sns_approver;
COMMIT;
