variable "subscription_id" {
  description = "Azure subscription ID. Supply with TF_VAR_subscription_id; never commit it."
  type        = string
}

variable "admin_object_id" {
  description = "Entra object ID of the human admin (TF_VAR_admin_object_id)."
  type        = string
}

variable "ci_principal_object_id" {
  description = "Object ID of the tailord-github-actions service principal (TF_VAR_ci_principal_object_id)."
  type        = string
}
