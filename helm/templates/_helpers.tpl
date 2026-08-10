{{/*
Common helpers for the tryn-observed chart.
*/}}

{{- define "tryn.fullname" -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "tryn.labels" -}}
app.kubernetes.io/name: {{ include "tryn.fullname" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
tryn-observed.io/component: {{ .Values.component | default "platform" }}
{{- end -}}

{{- define "tryn.selectorLabels" -}}
app.kubernetes.io/name: {{ include "tryn.fullname" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "tryn.image" -}}
{{- $registry := .Values.imageRegistry | default "" -}}
{{- $namespace := .Values.imageNamespace | default "library" -}}
{{- $repo := .repository -}}
{{- if $registry -}}
{{- printf "%s/%s/%s" $registry $namespace $repo -}}
{{- else -}}
{{- printf "%s/%s" $namespace $repo -}}
{{- end -}}
{{- end -}}