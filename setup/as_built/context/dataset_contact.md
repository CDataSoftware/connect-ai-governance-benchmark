---
type: dataset
catalog: CRM_Live
source: CRM
---

# Contact

CRM Contact object, queried as `[CRM_Live].[CRM_SCHEMA].[Contact]`. One row per person at a customer account. Not used by the Account health score or usage trend rules.

## Fields

### Id
Type: String. CRM contact Id.

### AccountId
Type: String. The contact's account; equals Account.Id (the CRM Id, not Ext_Account_Id__c).

### FirstName
Type: String. First name.

### LastName
Type: String. Last name.

### Title
Type: String. Job title.

### Email
Type: String. Email address.

## Join hints

- Contact.AccountId = Account.Id
