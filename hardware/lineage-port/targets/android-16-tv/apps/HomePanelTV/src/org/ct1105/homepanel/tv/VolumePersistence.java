package org.ct1105.homepanel.tv;

/** Implemented by the Android 16 product's application, which remembers media volume. */
interface VolumePersistence {
    void persistCurrentIfNonZero();
}
