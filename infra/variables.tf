variable "location" {
  type    = string
  default = "australiaeast"
}

variable "resource_group_name" {
  description = "Created by bootstrap.sh so the pipeline identity can be scoped to it."
  type        = string
  default     = "rg-risklens"
}

variable "acr_name" {
  description = "Container registry created by bootstrap.sh."
  type        = string
}

variable "image_tag" {
  description = "Image tag to run (the git commit SHA in CD)."
  type        = string
  default     = "latest"
}

variable "eventhub_capacity" {
  description = "Throughput units. 1 TU = 1 MB/s or 1,000 events/s ingress. Raise only for load tests."
  type        = number
  default     = 1
}

variable "scorer_min_replicas" {
  description = "0 when idle to save credit, 2 during load tests to avoid cold starts."
  type        = number
  default     = 0
}

variable "scorer_max_replicas" {
  type    = number
  default = 10
}

variable "updater_max_replicas" {
  description = "Never useful above the partition count (32)."
  type        = number
  default     = 8
}

variable "alert_email" {
  description = "Budget alert address. Empty disables the budget."
  type        = string
  default     = ""
  sensitive   = true
}

variable "budget_amount" {
  description = "Monthly budget for the resource group, in the billing currency which is INR"
  type        = number
  default     = 5000
}

variable "developer_object_id" {
  description = "Entra object ID of the developer who runs the investigator locally. Empty skips the roles."
  type        = string
  default     = ""
}

variable "pipeline_object_id" {
  description = "Object ID of the GitHub pipeline service principal. Empty skips its Key Vault role."
  type        = string
  default     = ""
}
