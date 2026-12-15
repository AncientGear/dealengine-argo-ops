{{/*
Image reference: an immutable digest wins (AWS contract); otherwise a tag
(local lab, images side-loaded into the nodes). One of them is required.
*/}}
{{- define "frontend.image" -}}
{{- $repo := required "image.repository is required" .Values.image.repository -}}
{{- if .Values.image.digest -}}
{{- printf "%s@%s" $repo .Values.image.digest -}}
{{- else if .Values.image.tag -}}
{{- printf "%s:%s" $repo .Values.image.tag -}}
{{- else -}}
{{- fail "image.tag or image.digest is required" -}}
{{- end -}}
{{- end -}}
