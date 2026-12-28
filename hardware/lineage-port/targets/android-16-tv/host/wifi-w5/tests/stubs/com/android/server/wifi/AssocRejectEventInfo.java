package com.android.server.wifi;

public class AssocRejectEventInfo {
    public String ssid, bssid;
    public int statusCode;
    public boolean timedOut;
    public MboOceController.MboAssocDisallowedAttr mboAssocDisallowedInfo;
    public MboOceController.OceRssiBasedAssocRejectAttr oceRssiBasedAssocRejectInfo;
}
